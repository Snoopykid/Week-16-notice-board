"""Notice board HTTP endpoints."""
import os
from datetime import datetime
from contextlib import contextmanager
from pathlib import Path

import psycopg
from dotenv import load_dotenv
from psycopg.rows import dict_row
from flask import Flask, jsonify, request, send_from_directory
from flask.json.provider import DefaultJSONProvider
from board_queries import keyword_posts, read_post
from rag_chat import routes as rag_routes

load_dotenv(Path(__file__).resolve().with_name(".env"), override=False)

app = Flask(__name__, static_folder="static")
class BoardJSON(DefaultJSONProvider):
    def default(self, value):
        if isinstance(value, datetime):
            return value.isoformat()
        return super().default(value)

app.json = BoardJSON(app)
DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql://board:board@localhost:5432/board")

@contextmanager
def db():
    with psycopg.connect(DATABASE_URL, row_factory=dict_row) as conn:
        yield conn

def required(data, key, limit):
    value = data.get(key)
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > limit:
        raise ValueError(f"{key}은(는) 1~{limit}자로 입력해 주세요.")
    return value.strip()

@app.errorhandler(ValueError)
def invalid(error):
    return jsonify(error=str(error)), 400

def payload():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ValueError("JSON 객체를 입력해 주세요.")
    return data

@app.get("/")
def index():
    return send_from_directory("static", "index.html")

@app.get("/api/posts")
def posts():
    try:
        page = int(request.args.get("page", "1"))
        if page < 1 or page > 100000:
            raise ValueError()
    except ValueError:
        raise ValueError("페이지 번호가 올바르지 않습니다.")
    query = request.args.get("q", "").strip()
    tag = request.args.get("tag", "").strip()
    if len(query) > 200 or len(tag) > 40:
        raise ValueError("검색어 또는 태그가 너무 깁니다.")
    with db() as conn:
        rows = keyword_posts(conn, query, tag, 21, (page-1)*20)
        tags = conn.execute("SELECT name FROM tags ORDER BY name").fetchall()
    return jsonify(items=rows[:20], has_more=len(rows)>20, tags=[x["name"] for x in tags])

@app.get("/api/posts/<int:post_id>")
def post_detail(post_id):
    with db() as conn:
        post = read_post(conn, post_id)
    if not post:
        return jsonify(error="게시글을 찾을 수 없습니다."), 404
    return jsonify(post)

@app.post("/api/posts")
def create_post():
    data = payload()
    title, body, author = required(data,"title",200), required(data,"body",20000), required(data,"author",80)
    raw = data.get("tags", [])
    if not isinstance(raw, list) or len(raw)>20 or any(not isinstance(t,str) or len(t.strip())>40 for t in raw):
        raise ValueError("태그는 40자 이하 문자열로 최대 20개까지 입력해 주세요.")
    tags = list(dict.fromkeys(t.strip().lower() for t in raw if t.strip()))
    with db() as conn:
        post = conn.execute("INSERT INTO posts (title,body,author) VALUES (%s,%s,%s) RETURNING id", (title,body,author)).fetchone()
        for tag in tags:
            row = conn.execute("INSERT INTO tags (name) VALUES (%s) ON CONFLICT (name) DO UPDATE SET name=EXCLUDED.name RETURNING id", (tag,)).fetchone()
            conn.execute("INSERT INTO post_tags(post_id,tag_id) VALUES (%s,%s)", (post["id"],row["id"]))
    return jsonify(post), 201

@app.post("/api/posts/<int:post_id>/comments")
def create_comment(post_id):
    data = payload()
    author, body = required(data,"author",80), required(data,"body",5000)
    with db() as conn:
        if not conn.execute("SELECT 1 FROM posts WHERE id=%s", (post_id,)).fetchone():
            return jsonify(error="게시글을 찾을 수 없습니다."), 404
        comment = conn.execute("INSERT INTO comments(post_id,author,body) VALUES (%s,%s,%s) RETURNING id,author,body,created_at", (post_id,author,body)).fetchone()
    return jsonify(comment), 201

app.register_blueprint(rag_routes(db, payload, required))

if __name__ == "__main__":
    app.run(port=5000)
