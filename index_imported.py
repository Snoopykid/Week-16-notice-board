"""Build and atomically publish the D index for imported posts and real comments."""

from contextlib import closing
from hashlib import sha256
from pathlib import Path
import sqlite3
from time import sleep

from app import db
from llm import LLMError
from openai_backend import embed_documents, index_config, openai_documents

CACHE = Path(__file__).resolve().parent / "ignore" / "rag-openai-import.sqlite3"

SOURCE_QUERY = """
    SELECT p.id, p.title, p.body,
           ARRAY(SELECT t.name FROM post_tags pt JOIN tags t ON t.id=pt.tag_id
                 WHERE pt.post_id=p.id ORDER BY t.name) AS tags,
           COALESCE((SELECT jsonb_agg(jsonb_build_object('id',c.id,'body',c.body) ORDER BY c.id)
                     FROM comments c WHERE c.post_id=p.id), '[]'::jsonb) AS comments
    FROM imported_posts i JOIN posts p ON p.id=i.post_id ORDER BY p.id
"""


def digest(value):
    return sha256(value.encode("utf-8")).hexdigest()


def retry(function, *args):
    for attempt in range(6):
        try:
            return function(*args)
        except LLMError as error:
            if "insufficient_quota" in error.quota_ids:
                raise SystemExit(f"{error}. 현재 색인과 캐시는 보존됩니다.") from None
            if attempt == 5 or error.status not in (429, 500, 502, 503, 504):
                raise
            delay = (error.retry_after or 60) if error.status == 429 else 2**attempt
            if function is embed_documents:
                print(f"OpenAI HTTP {error.status}; {delay}초 후 임베딩 재시도", flush=True)
            sleep(delay)


def main():
    config = index_config()
    CACHE.parent.mkdir(exist_ok=True)
    with db() as conn:
        posts = conn.execute(SOURCE_QUERY).fetchall()
        published = conn.execute("SELECT content, embedding::text FROM rag_openai_chunks WHERE config=%s",
                                 (config,)).fetchall()
    if not posts:
        raise RuntimeError("수집 게시글이 없습니다.")

    with closing(sqlite3.connect(CACHE, timeout=30)) as cache:
        cache.execute("PRAGMA journal_mode=WAL")
        cache.execute("CREATE TABLE IF NOT EXISTS vectors(digest TEXT PRIMARY KEY,vector TEXT NOT NULL)")
        existing = {row["content"]: row["embedding"] for row in published}
        existing.update(dict(cache.execute("SELECT digest, vector FROM vectors")))
        print(f"수집 글 {len(posts)}개, 실제 댓글 {sum(len(post['comments']) for post in posts)}개", flush=True)
        entries = []
        for post in posts:
            documents = openai_documents(post["title"], post["body"], post["tags"], post["comments"])
            entries.extend((post["id"], document) for document in documents)
        print(f"청킹 완료: {len(entries)}개", flush=True)
        keys = {doc: digest(f"{config}:{doc}") for _, doc in entries}
        missing = [doc for doc, key in keys.items() if doc not in existing and key not in existing]
        print(f"재사용 {len(keys)-len(missing)}개, 신규 {len(missing)}개 임베딩", flush=True)
        for first in range(0, len(missing), 24):
            batch = missing[first:first+24]
            vectors = retry(embed_documents, batch)
            values = [(keys[doc], str(vector)) for doc, vector in zip(batch, vectors, strict=True)]
            with cache:
                cache.executemany("INSERT OR REPLACE INTO vectors VALUES (?,?)", values)
            existing.update(values)
            print(f"임베딩 {first+len(batch)}/{len(missing)}", flush=True)

    with db() as conn, conn.cursor() as cursor:
        cursor.execute("LOCK TABLE posts, comments, imported_posts, post_tags, tags IN SHARE MODE")
        cursor.execute("LOCK TABLE rag_openai_chunks IN SHARE ROW EXCLUSIVE MODE")
        if conn.execute(SOURCE_QUERY).fetchall() != posts:
            raise RuntimeError("색인 중 원본이 변경됐습니다. 같은 명령을 재실행해 주세요.")
        current = conn.execute("""
            SELECT c.post_id,c.content FROM rag_openai_chunks c
            JOIN imported_posts i ON i.post_id=c.post_id
            WHERE c.config=%s ORDER BY c.post_id,c.id
        """, (config,)).fetchall()
        if [(row["post_id"], row["content"]) for row in current] == entries:
            print(f"D 색인 변경 없음: 수집 글 {len(posts)}개, 청크 {len(entries)}개", flush=True)
            return
        cursor.execute("""DELETE FROM rag_openai_chunks WHERE config=%s
                          AND post_id IN (SELECT post_id FROM imported_posts)""", (config,))
        cursor.executemany(
            "INSERT INTO rag_openai_chunks(post_id,config,content,embedding) VALUES (%s,%s,%s,%s::vector)",
            [(post_id, config, doc, existing[doc] if doc in existing else existing[keys[doc]])
             for post_id, doc in entries],
        )
    print(f"D 색인 전환 완료: 수집 글 {len(posts)}개, 청크 {len(entries)}개", flush=True)


if __name__ == "__main__":
    main()
