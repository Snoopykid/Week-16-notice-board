"""게시판 웹 서버. 화면 3개(목록, 상세, 글쓰기)와 게시글·댓글 API를 제공한다."""
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from dotenv import load_dotenv
from flask import Flask, jsonify, render_template, request
from pymongo import MongoClient
from pymongo.errors import DuplicateKeyError

from agent import classify, run_agent
from build_index import index_post
from mcp_client import call_tool
from rag import answer_question, embed

load_dotenv()
app = Flask(__name__)
app.json.ensure_ascii = False
# 화면(templates)을 고치면 서버를 다시 켜지 않아도 새로고침으로 반영한다.
app.config["TEMPLATES_AUTO_RELOAD"] = True

client = MongoClient(os.getenv("MONGO_URI", "mongodb://localhost:27017/jungle_board"),
                     serverSelectionTimeoutMS=3000)
db = client.get_default_database("jungle_board")
posts = db.posts
rag_logs = db.rag_logs
agent_logs = db.agent_logs
MAX_QUESTION = 1000
MAX_DRAFT_BODY = 8000
DEFAULT_REQUEST = "이 초안을 게시판에 올려도 되는지 점검해 줘."
# 사이드바 질문 중 Agent가 맡는 유형. 나머지는 RAG로 답한다 (docs/decisions/0062).
SIDEBAR_AGENT_TYPES = ("중복 확인", "운영자 보조", "주간 리포트", "댓글 요약")
# "p29를"처럼 한글이 바로 붙어도 찾는다.
POST_ID_IN_TEXT = re.compile(r"(?<![A-Za-z0-9])p\d+(?!\d)", re.IGNORECASE)
# 임베딩은 CPU에서 수십 초까지 걸려 응답 뒤에 처리한다. 작업자가 하나라 갱신 순서가 섞이지 않는다.
indexer = ThreadPoolExecutor(max_workers=1)


def now():
    """seed 데이터와 같은 형식의 현재 시각."""
    return datetime.now().isoformat(timespec="seconds")


def to_json(doc):
    doc["id"] = doc.pop("_id")
    return doc


def error(message, status=400):
    return jsonify({"error": message}), status


def not_found():
    return error("없는 게시글입니다.", 404)


def read_fields(*names):
    """요청 JSON에서 필수 문자열 필드를 꺼낸다. (값, 오류 문구) 중 하나만 채워진다."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return None, "JSON 객체를 보내 주세요."
    values = {}
    for name, label in names:
        value = data.get(name)
        if not isinstance(value, str) or not value.strip():
            return None, f"{label}을(를) 입력해 주세요."
        values[name] = value.strip()
    return values, None


def parse_tags(raw):
    """쉼표 문자열 또는 문자열 배열을 중복 없는 태그 목록으로 바꾼다."""
    if isinstance(raw, str):
        raw = raw.split(",")
    if not isinstance(raw, list):
        return []
    return list(dict.fromkeys(t.strip() for t in raw if isinstance(t, str) and t.strip()))


def next_id():
    numbers = [int(d["_id"][1:]) for d in posts.find({}, {"_id": 1})]
    return f"p{max(numbers, default=0) + 1:02}"


def reindex(post_id):
    """저장된 글을 다시 읽어 인덱스를 갱신한다. 실패해도 저장은 유지한다."""
    try:
        doc = posts.find_one({"_id": post_id})
        if doc is not None:
            index_post(doc)
    except Exception:
        app.logger.exception("%s 인덱스 갱신 실패. python build_index.py로 복구하세요.", post_id)


# 화면
@app.get("/")
def list_page():
    return render_template("list.html")


@app.get("/posts/<post_id>")
def detail_page(post_id):
    return render_template("detail.html", post_id=post_id)


@app.get("/write")
def write_page():
    return render_template("write.html")


# API
@app.get("/api/posts")
def list_posts():
    result = []
    for doc in posts.find({}, {"body": 0}).sort([("created_at", -1), ("_id", -1)]):
        doc["comment_count"] = len(doc.pop("comments", []))
        result.append(to_json(doc))
    return jsonify(result)


@app.get("/api/posts/<post_id>")
def get_post(post_id):
    doc = posts.find_one({"_id": post_id})
    if doc is None:
        return not_found()
    return jsonify(to_json(doc))


@app.post("/api/posts")
def create_post():
    values, message = read_fields(("title", "제목"), ("body", "본문"), ("author", "작성자"))
    if message:
        return error(message)
    doc = {**values, "tags": parse_tags(request.get_json().get("tags")),
           "comments": [], "created_at": now()}
    for _ in range(3):
        doc["_id"] = next_id()
        try:
            posts.insert_one(doc)
            indexer.submit(reindex, doc["_id"])
            return jsonify(to_json(doc)), 201
        except DuplicateKeyError:
            continue
    return error("저장하지 못했습니다. 다시 시도해 주세요.", 409)


@app.post("/api/posts/<post_id>/comments")
def create_comment(post_id):
    values, message = read_fields(("author", "작성자"), ("body", "댓글 내용"))
    if message:
        return error(message)
    comment = {**values, "created_at": now()}
    if posts.update_one({"_id": post_id}, {"$push": {"comments": comment}}).matched_count == 0:
        return not_found()
    indexer.submit(reindex, post_id)
    return jsonify(comment), 201


@app.post("/api/posts/<post_id>/summary")
def summarize_post(post_id):
    """할 일이 정해진 기능이라 Agent 없이 MCP tool을 바로 부른다. 로그는 tool_logs에 남는다."""
    if posts.count_documents({"_id": post_id}, limit=1) == 0:
        return not_found()
    result = run_summary(post_id)
    if result is None:
        return error("요약을 만들지 못했습니다. 잠시 후 다시 시도해 주세요.", 502)
    return jsonify(result)


def run_summary(post_id):
    """MCP summarize_thread를 부른다. 실패하면 None. 호출 로그는 MCP 서버가 tool_logs에 남긴다."""
    try:
        result = call_tool("summarize_thread", {"post_id": post_id})
    except Exception:
        app.logger.exception("MCP 호출 실패")
        result = {"error": "MCP 호출 실패"}
    if "error" in result:
        app.logger.error("%s 요약 실패: %s", post_id, result["error"])
        return None
    return result


def read_question():
    """질문을 꺼낸다. (질문, 오류 문구)를 돌려준다."""
    values, message = read_fields(("question", "질문"))
    if message:
        return None, message
    if len(values["question"]) > MAX_QUESTION:
        return None, f"질문은 {MAX_QUESTION}자까지 입력할 수 있습니다."
    return values["question"], None


def rag_answer(question, extra=None):
    """RAG로 답하고 rag_logs에 남긴다. 화면용 결과나 오류 응답을 돌려준다."""
    started = time.time()
    log = {"question": question, "model": os.getenv("CHAT_MODEL"), "created_at": now(), **(extra or {})}
    try:
        result = answer_question(question)
    except Exception as e:  # 검색이나 모델 호출 실패도 로그에 남긴다.
        app.logger.exception("RAG 질의 실패")
        save_log(rag_logs, {**log, "error": f"{type(e).__name__}: {e}"}, started)
        return error("답변을 만들지 못했습니다. 잠시 후 다시 시도해 주세요.", 502)

    save_log(rag_logs, {**log, **result}, started)
    return jsonify({k: result[k] for k in ("answer", "sources", "grounded")})


def summary_answer(post_id):
    """보고 있는 글을 요약해 사이드바 모양으로 돌려준다 (Agent 없이, docs/decisions/0062)."""
    result = run_summary(post_id)
    if result is None:
        return error("요약을 만들지 못했습니다. 잠시 후 다시 시도해 주세요.", 502)
    return jsonify({"answer": result["summary"], "sources": [{"post_id": result["post_id"], "title": result["title"]}],
                    "grounded": True, "plain": True, "tools": [{"name": "summarize_thread", "ok": True}],
                    "failures": []})


@app.post("/api/rag/ask")
def ask():
    question, message = read_question()
    if message:
        return error(message)
    return rag_answer(question)


@app.post("/api/ask")
def ask_sidebar():
    """사이드바 질문. 유형을 나눠 기간·댓글 수가 필요한 요청은 Agent로, 나머지는 RAG로 답한다."""
    question, message = read_question()
    if message:
        return error(message)
    # 상세 화면에서는 보고 있는 글 ID가 온다. 주소는 바꿀 수 있으니 있는 글인지 확인한다.
    post_id = (request.get_json(silent=True) or {}).get("post_id")
    if not isinstance(post_id, str) or posts.count_documents({"_id": post_id}, limit=1) == 0:
        post_id = None
    try:
        request_type = classify(question, False)
    except Exception:  # 분류가 안 되면 기본인 RAG로 답한다.
        app.logger.exception("요청 분류 실패")
        request_type = "게시판 질문"
    extra = {"source": "sidebar", "request_type": request_type}
    if request_type not in SIDEBAR_AGENT_TYPES:
        return rag_answer(question, extra)
    # 보고 있는 글의 요약은 할 일이 정해져 있어 Agent 없이 바로 부른다. 다른 글 ID를 적었으면 Agent에 맡긴다.
    mentioned = {m.lower() for m in POST_ID_IN_TEXT.findall(question)}
    if request_type == "댓글 요약" and post_id and mentioned <= {post_id.lower()}:
        return summary_answer(post_id)

    started = time.time()
    log = {"request": question, "draft": None, "model": os.getenv("CHAT_MODEL"), "created_at": now(), **extra}
    try:
        result = run_agent(question, None, log, request_type)
    except Exception as e:
        app.logger.exception("Agent 실행 실패")
        save_log(agent_logs, {**log, "error": f"{type(e).__name__}: {e}"}, started)
        return error("답변을 만들지 못했습니다. 잠시 후 다시 시도해 주세요.", 502)
    save_log(agent_logs, log, started)
    # 사이드바가 RAG 답과 같은 모양으로 그릴 수 있게 맞춘다. Agent 답은 마크다운 없이 쓰게 했다.
    return jsonify({
        "answer": result["answer"],
        "sources": [{"post_id": p["id"], "title": p["title"]} for p in result["posts"]],
        "grounded": True,
        "plain": True,
        "tools": result["tools"],
        "failures": result["failures"],
    })


def read_agent_request():
    """요청 문장과 초안을 꺼낸다. (요청, 초안, 오류 문구)를 돌려준다."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return None, None, "JSON 객체를 보내 주세요."
    text = data.get("request") or ""
    raw = data.get("draft") or {}
    if not isinstance(text, str) or not isinstance(raw, dict):
        return None, None, "입력 형식이 다릅니다."
    text = text.strip()
    title, body = (str(raw.get(name) or "").strip() for name in ("title", "body"))
    draft = {"title": title, "body": body, "tags": parse_tags(raw.get("tags"))} if title or body else None
    if not text and not draft:
        return None, None, "점검할 제목이나 본문을 입력해 주세요."
    if len(text) > MAX_QUESTION:
        return None, None, f"요청은 {MAX_QUESTION}자까지 입력할 수 있습니다."
    if len(title) > 200 or len(body) > MAX_DRAFT_BODY:
        return None, None, f"제목은 200자, 본문은 {MAX_DRAFT_BODY}자까지 점검할 수 있습니다."
    return text or DEFAULT_REQUEST, draft, None


@app.post("/api/agent/run")
def agent_run():
    text, draft, message = read_agent_request()
    if message:
        return error(message)
    started = time.time()
    log = {"request": text, "draft": draft, "model": os.getenv("CHAT_MODEL"), "created_at": now()}
    try:
        result = run_agent(text, draft, log)
    except Exception as e:  # 분류, 모델, MCP 연결 실패도 로그에 남긴다.
        app.logger.exception("Agent 실행 실패")
        save_log(agent_logs, {**log, "error": f"{type(e).__name__}: {e}"}, started)
        return error("점검하지 못했습니다. 잠시 후 다시 시도해 주세요.", 502)
    save_log(agent_logs, log, started)
    return jsonify(result)


def save_log(collection, log, started):
    log["elapsed_ms"] = round((time.time() - started) * 1000)
    try:
        collection.insert_one(log)
    except Exception:  # 로그 저장 실패로 답변을 버리지 않는다.
        app.logger.exception("%s 저장 실패", collection.name)


if __name__ == "__main__":
    embed(["준비"])  # 임베딩 모델은 서버를 켤 때 한 번만 로딩한다.
    app.run(host="127.0.0.1", port=int(os.getenv("PORT", "5001")), debug=False)
