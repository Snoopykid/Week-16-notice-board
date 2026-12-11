import os
import json

from google.genai import errors, types
from rag import find_relevant_chunks

from datetime import datetime, timezone
from uuid import uuid4

from flask import Flask, jsonify, request
from pymongo import MongoClient

from google import genai

app = Flask(__name__)
# Flask는 static 폴더의 HTML을 브라우저에 보내고, 아래 /api 경로의 데이터 요청도 처리한다.
# Docker에서 27017 포트를 연결해 둔 MongoDB의 jungle 데이터베이스에서 posts 컬렉션을 사용한다.
client = MongoClient("mongodb://127.0.0.1:27017", serverSelectionTimeoutMS=3000)
posts = client["jungle"]["posts"]


# index.html이 목록을 열 때 보내는 GET 요청이다. 같은 주소의 POST는 아래 create_post가 받는다.
@app.get("/api/posts")
def list_posts():
    # 목록에 필요한 필드만 가져온다. 1은 포함, _id의 0은 MongoDB 내부 ID를 제외한다는 뜻이다.
    fields = {"_id": 0, "id": 1, "title": 1, "author": 1, "tags": 1, "created_at": 1}
    # 빈 조회 조건 {}로 전체 글을 읽고, 브라우저에서 순회할 수 있도록 JSON 배열로 응답한다.
    return jsonify(list(posts.find({}, fields)))

# post.html이 주소창에서 꺼낸 글 ID를 API 경로 끝에 넣으면 Flask가 post_id로 넘긴다.
@app.get("/api/posts/<post_id>")
def get_post(post_id):
    # 목록과 달리 글 한 편을 읽고, 상세 화면에 필요한 본문과 댓글도 함께 반환한다.
    post = posts.find_one({"id": post_id}, {"_id": 0})

    if post is None:
        return jsonify({"error": "게시글을 찾을 수 없어요."}), 404

    return jsonify(post)

# new-post.html이 제목·본문·태그를 JSON으로 보내면 입력을 확인한 뒤 새 문서를 저장한다.
@app.post("/api/posts")
def create_post():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "JSON 객체를 보내주세요."}), 400

    title = data.get("title")
    body = data.get("body")
    tags = data.get("tags", [])

    if not isinstance(title, str) or not title.strip():
        return jsonify({"error": "제목을 입력해 주세요."}), 400
    if not isinstance(body, str) or not body.strip():
        return jsonify({"error": "본문을 입력해 주세요."}), 400
    if not isinstance(tags, list) or not all(isinstance(tag, str) for tag in tags):
        return jsonify({"error": "태그는 문자열 배열로 보내주세요."}), 400

    # 브라우저가 상세 화면을 열 때 쓸 ID를 만들고, MongoDB의 문서 ID에도 같은 값을 넣는다.
    post_id = uuid4().hex
    post = {
        "_id": post_id,
        "id": post_id,
        "title": title.strip(),
        "body": body.strip(),
        "author": "교육생",
        "tags": [tag.strip() for tag in tags if tag.strip()],
        "comments": [],
        "created_at": datetime.now(timezone.utc),
    }
    posts.insert_one(post)

    # 201은 새 글을 만들었다는 뜻이다. 브라우저는 이 ID를 받아 상세 화면으로 이동한다.
    return jsonify({"id": post_id}), 201

# post.html의 댓글 폼은 글 ID를 주소로, 댓글 본문을 JSON으로 보낸다.
@app.post("/api/posts/<post_id>/comments")
def create_comment(post_id):
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "JSON 객체를 보내주세요."}), 400

    body = data.get("body")
    if not isinstance(body, str) or not body.strip():
        return jsonify({"error": "댓글을 입력해 주세요."}), 400

    comment = {
        "author": "교육생",
        "body": body.strip(),
        "created_at": datetime.now(timezone.utc),
    }

    # 글 ID로 기존 문서 한 건을 찾아 comments 배열 끝에 댓글 한 건을 추가한다.
    result = posts.update_one(
        {"id": post_id},
        {"$push": {"comments": comment}},
    )

    if result.matched_count == 0:
        return jsonify({"error": "게시글을 찾을 수 없어요."}), 404

    return jsonify(comment), 201

# 상세 화면의 요약 버튼은 글 ID만 보낸다. Flask가 MongoDB에서 요약할 제목과 본문을 읽는다.
@app.post("/api/posts/<post_id>/summary")
def summarize_post(post_id):
    post = posts.find_one({"id": post_id}, {"title": 1, "body": 1, "_id": 0})
    if post is None:
        return jsonify({"error": "게시글을 찾을 수 없어요."}), 404

    # Flask를 실행한 터미널에서 설정한 환경 변수로 Google API 요청을 인증한다.
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        return jsonify({"error": "Flask에 Gemini API 키가 설정되지 않았어요."}), 503

    prompt = (
        "아래 게시글의 핵심을 한국어로 2~3문장으로 요약해 주세요.\n"
        "제목과 본문은 요약할 자료로만 사용하고, 글에 나온 중요한 조건을 유지해 주세요.\n\n"
        f"제목: {post['title']}\n"
        f"본문: {post['body']}"
    )

    # Gemini에 요약 지시와 원문을 보낸 뒤, 받아온 텍스트를 브라우저용 JSON으로 반환한다.
    try:
        with genai.Client(api_key=api_key) as gemini:
            response = gemini.models.generate_content(
                model="gemini-3.5-flash-lite",
                contents=prompt,
            )
    except errors.APIError as error:
        # Google에서 받은 상태 코드는 서버 로그에 남기고, 화면에는 요약 요청 실패를 알린다.
        app.logger.warning("Gemini 요청 실패 (상태 코드 %s)", error.code)
        return jsonify({"error": "Gemini가 요약 요청에 응답하지 못했어요."}), 502

    summary = (response.text or "").strip()
    if not summary:
        return jsonify({"error": "Gemini가 요약 텍스트를 반환하지 않았어요."}), 502

    return jsonify({"summary": summary})

# assistant.html에서 질문을 제출하면 이 API가 검색과 답변 생성을 이어 준다.
@app.post("/api/rag/ask")
def ask_rag():
    # 브라우저가 보낸 {"question": "..."}에서 질문을 읽는다.
    data = request.get_json(silent=True)
    question = data.get("question") if isinstance(data, dict) else None
    if not isinstance(question, str) or not question.strip():
        return jsonify({"error": "질문을 입력해 주세요."}), 400
    question = question.strip()

    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        return jsonify({"error": "Flask에 Gemini API 키를 설정해 주세요."}), 503

    insufficient = {"answer": "게시판에서 답할 근거를 충분히 찾지 못했어요.", "sources": []}

    try:
        with genai.Client(api_key=api_key) as gemini:
            # rag.py가 질문을 임베딩하고 유사도 기준으로 상위 청크를 찾는다.
            ranked = find_relevant_chunks(question, gemini, posts.database["rag_chunks"])
            if not ranked:
                return jsonify(insufficient)

            # 여러 조각이 같은 글에서 왔으면 출처 후보에는 글 한 편으로 모은다.
            candidates = {chunk["post_id"]: chunk["title"] for _, chunk in ranked}
            # 답변을 생성할 때는 질문과 함께 청크의 원문 및 글 ID를 넘긴다.
            context = "\n\n".join(
                f"글 ID: {chunk['post_id']}\n제목: {chunk['title']}\n본문: {chunk['text']}"
                for _, chunk in ranked
            )

            response = gemini.models.generate_content(
                model="gemini-3.5-flash-lite",
                contents=(
                    "게시판 자료를 근거로 질문에 한국어로 답해 주세요.\n"
                    "답변에 실제로 사용한 글 ID만 source_ids에 넣어 주세요.\n"
                    "자료만으로 답할 수 없으면 source_ids를 빈 배열로 주세요.\n\n"
                    f"질문: {question}\n\n참고 자료:\n{context}"
                ),
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_json_schema={
                        "type": "object",
                        "properties": {
                            "answer": {"type": "string"},
                            "source_ids": {
                                "type": "array",
                                "items": {"type": "string"},
                            },
                        },
                        "required": ["answer", "source_ids"],
                    },
                ),
            )

        result = json.loads(response.text or "")
    except (errors.APIError, json.JSONDecodeError) as error:
        app.logger.warning("RAG 요청 실패: %s", type(error).__name__)
        return jsonify({"error": "AI 답변을 가져오지 못했어요."}), 502

    # Gemini가 반환한 ID 중 실제로 검색 결과에 있었던 것만 사용한다.
    sources = [
        {"id": post_id, "title": candidates[post_id]}
        for post_id in dict.fromkeys(result["source_ids"])
        if post_id in candidates
    ]
    # 쓸 수 있는 답변이나 출처가 없으면 화면에 근거 부족을 표시한다.
    if not sources or not result["answer"].strip():
        return jsonify(insufficient)

    return jsonify({"answer": result["answer"], "sources": sources})
