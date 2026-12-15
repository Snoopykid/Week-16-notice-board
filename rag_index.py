"""Build or refresh the board's retrieval chunks from PostgreSQL."""

import argparse
from pathlib import Path

import psycopg

from app import db
from llm import EMBEDDING_MODEL, LLMError, embed_documents
from openai_backend import embed_documents as embed_openai
from openai_backend import generate_json, index_config, openai_documents

CHUNK_SIZE = 1000
CHUNK_OVERLAP = 120
BATCH_SIZE = 16


def split_text(text):
    text = text.strip()
    start = 0
    while start < len(text):
        end = min(start + CHUNK_SIZE, len(text))
        if end < len(text):
            boundary = max(
                text.rfind("\n", start + CHUNK_SIZE // 2, end),
                text.rfind(" ", start + CHUNK_SIZE // 2, end),
            )
            if boundary != -1:
                end = boundary + 1
        yield text[start:end].strip()
        if end == len(text):
            break
        start = end - CHUNK_OVERLAP


def make_chunks(title, body, tags, comments):
    prefix = f"title: {title} | text: "
    context = f"태그: {', '.join(tags)}\n" if tags else ""
    chunks = [(None, f"{prefix}{context}{part}") for part in split_text(body)]
    for comment in comments:
        chunks.extend(
            (comment["id"], f"{prefix}{context}댓글: {part}")
            for part in split_text(comment["body"])
        )
    return chunks


def get_post(conn, post_id):
    return conn.execute("""
            SELECT title, body,
                   ARRAY(SELECT t.name FROM post_tags pt JOIN tags t ON t.id=pt.tag_id
                         WHERE pt.post_id=p.id ORDER BY t.name) AS tags,
                   COALESCE((SELECT jsonb_agg(jsonb_build_object('id', c.id, 'body', c.body)
                                              ORDER BY c.id)
                             FROM comments c WHERE c.post_id=p.id), '[]'::jsonb) AS comments
            FROM posts p WHERE id=%s
        """, (post_id,)).fetchone()


def refresh_d_post(post_id):
    with db() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(%s)", (post_id,))
        post = get_post(conn, post_id)
        if not post:
            raise ValueError("게시글을 찾을 수 없습니다.")
        config = index_config()
        documents = list(openai_documents(**post))
        existing = conn.execute("""
            SELECT content, embedding::text FROM rag_openai_chunks
            WHERE post_id=%s AND config=%s ORDER BY id
        """, (post_id, config)).fetchall()
        if documents == [row["content"] for row in existing]:
            return len(documents), 0
        vectors = {row["content"]: row["embedding"] for row in existing}
        missing = list(dict.fromkeys(doc for doc in documents if doc not in vectors))
        for start in range(0, len(missing), BATCH_SIZE):
            batch = missing[start:start+BATCH_SIZE]
            vectors.update((doc, str(vector)) for doc, vector in zip(batch, embed_openai(batch), strict=True))
        conn.execute("DELETE FROM rag_openai_chunks WHERE post_id=%s AND config=%s", (post_id, config))
        with conn.cursor() as cursor:
            cursor.executemany(
                "INSERT INTO rag_openai_chunks(post_id,config,content,embedding) VALUES (%s,%s,%s,%s::vector)",
                [(post_id, config, document, vectors[document]) for document in documents],
            )
        return len(documents), len(missing)


def index_post(post_id, apply):
    with db() as conn:
        if apply:
            conn.execute("SELECT pg_advisory_xact_lock(%s)", (post_id,))
        post = get_post(conn, post_id)
        if not post:
            return 0, 0
        chunks = make_chunks(**post)
        if not apply:
            return len(chunks), 0
        existing = {
            row["chunk_index"]: (row["comment_id"], row["content"], row["embedding_model"])
            for row in conn.execute("""
                SELECT chunk_index, comment_id, content, embedding_model
                FROM rag_chunks WHERE post_id=%s
            """, (post_id,))
        }
        changed = [
            (index, comment_id, content)
            for index, (comment_id, content) in enumerate(chunks)
            if existing.get(index) != (comment_id, content, EMBEDDING_MODEL)
        ]
        for start in range(0, len(changed), BATCH_SIZE):
            batch = changed[start:start + BATCH_SIZE]
            vectors = embed_documents([content for _, _, content in batch])
            with conn.cursor() as cursor:
                cursor.executemany("""
                    INSERT INTO rag_chunks
                        (post_id, chunk_index, comment_id, content, embedding_model, embedding)
                    VALUES (%s, %s, %s, %s, %s, %s::vector)
                    ON CONFLICT (post_id, chunk_index) DO UPDATE SET
                        comment_id=EXCLUDED.comment_id, content=EXCLUDED.content,
                        embedding_model=EXCLUDED.embedding_model, embedding=EXCLUDED.embedding
                """, [
                    (post_id, index, comment_id, content, EMBEDDING_MODEL, str(vector))
                    for (index, comment_id, content), vector in zip(batch, vectors, strict=True)
                ])
        if any(index >= len(chunks) for index in existing):
            conn.execute("DELETE FROM rag_chunks WHERE post_id=%s AND chunk_index >= %s",
                         (post_id, len(chunks)))
        return len(chunks), len(changed)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--init", action="store_true", help="apply schema.sql")
    mode.add_argument("--smoke", action="store_true", help="call OpenAI with a fixed Korean prompt")
    mode.add_argument("--apply", action="store_true", help="send changed chunks to Gemini and save")
    mode.add_argument("--refresh-d", action="store_true", help="refresh one post in the Day 3 index")
    parser.add_argument("--post-id", type=int, help="restrict indexing to one post")
    args = parser.parse_args()
    if args.post_id is not None and (args.post_id < 1 or args.init or args.smoke):
        parser.error("--post-id requires a positive ID in preview or apply mode")
    if args.refresh_d and args.post_id is None:
        parser.error("--refresh-d requires --post-id")
    try:
        if args.refresh_d:
            chunks, saved = refresh_d_post(args.post_id)
            print(f"D 청크 {chunks}개, 신규·갱신 임베딩 {saved}개")
            return 0
        if args.smoke:
            result = generate_json("answer에 '연결 성공'을 반환하라.", {},
                                   {"type": "object", "properties": {"answer": {"type": "string"}},
                                    "required": ["answer"]})
            print(result["answer"])
            return 0
        with db() as conn:
            if args.init:
                conn.execute(Path(__file__).with_name("schema.sql").read_text(encoding="utf-8"))
                print("pgvector 및 RAG 스키마 준비 완료")
                return 0
            ids = [
                row["id"] for row in conn.execute(
                    "SELECT id FROM posts WHERE (%s::bigint IS NULL OR id=%s) ORDER BY id",
                    (args.post_id, args.post_id),
                )
            ]
        if args.post_id is not None and not ids:
            parser.exit(1, "게시글을 찾을 수 없습니다.\n")
        chunks = saved = 0
        for post_id in ids:
            count, updated = index_post(post_id, args.apply)
            chunks += count
            saved += updated
        print(f"게시글 {len(ids)}개, 청크 {chunks}개, 신규·갱신 임베딩 {saved}개")
        return 0
    except (LLMError, ValueError) as error:
        parser.exit(1, f"{error}\n")
    except psycopg.Error as error:
        message = error.diag.message_primary or "데이터베이스 연결에 실패했습니다."
        parser.exit(1, f"{message}\n")


if __name__ == "__main__":
    raise SystemExit(main())
