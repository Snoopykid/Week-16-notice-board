"""게시판 웹 서버. 화면 3개(목록, 상세, 글쓰기)와 게시글·댓글 API를 제공한다."""
import os
from datetime import datetime

from dotenv import load_dotenv
from flask import Flask, jsonify, render_template, request
from pymongo import MongoClient
from pymongo.errors import DuplicateKeyError

load_dotenv()
app = Flask(__name__)
app.json.ensure_ascii = False
# 화면(templates)을 고치면 서버를 다시 켜지 않아도 새로고침으로 반영한다.
app.config["TEMPLATES_AUTO_RELOAD"] = True

client = MongoClient(os.getenv("MONGO_URI", "mongodb://localhost:27017/jungle_board"),
                     serverSelectionTimeoutMS=3000)
posts = client.get_default_database("jungle_board").posts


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
    return jsonify(comment), 201


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.getenv("PORT", "5001")), debug=False)
