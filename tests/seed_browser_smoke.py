"""Verify a clean installation with the 30 shipped seed posts."""
from contextlib import redirect_stdout
from io import StringIO
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo
from playwright.sync_api import expect, sync_playwright

import board_db as board
import index_imported
from openai_backend import chunk_config, embedding_config, index_config
from rag_browser_smoke import ask, start_server


def browser_check(post_id, screenshots):
    server = start_server()
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel="chrome", headless=True)
            page = browser.new_page(viewport={"width": 1440, "height": 960})
            base = "http://127.0.0.1:5128/"
            page.goto(base + "#/chat")
            expect(page.locator(".chat-scope")).to_contain_text("30개")
            first = ask(page, "문맥 교환 글의 멘토 댓글은 무엇을 제안했나요?", 0)
            answer = first.locator(".chat-answer")
            expect(answer).to_contain_text("정의")
            expect(answer).to_contain_text("예제")
            link = first.locator(f'a[href="/#/posts/{post_id}"]')
            expect(link).to_have_text("문맥 교환을 이해하는 방법")
            expect(first).to_contain_text(f"글 #{post_id}")
            print("Seed citation:", answer.inner_text(), link.get_attribute("href"), flush=True)
            if screenshots:
                first.screenshot(path=screenshots / "seed-rag-citation.png", animations="disabled")
            link.click()
            expect(page.locator("#comment")).to_be_visible()
            assert page.url.endswith(f"#/posts/{post_id}")
            page.goto(base + "#/chat")
            unknown = ask(page, "이번 주 토요일 달 표면 식당 예약 전화번호는?", 0)
            expect(unknown.locator(".chat-answer")).to_contain_text("답변할 근거를 충분히 찾지 못했습니다")
            expect(unknown.locator(".chat-sources a")).to_have_count(0)
            print("Seed abstention:", unknown.locator(".chat-answer").inner_text(), flush=True)
            if screenshots:
                unknown.screenshot(path=screenshots / "seed-rag-abstention.png", animations="disabled")
            browser.close()
    finally:
        server.shutdown()
        server.server_close()


def verify(screenshots):
    assert embedding_config() == ("text-embedding-3-small", 768)
    assert chunk_config() == (1000, 130)
    name = f"seed_smoke_{uuid4().hex}"
    with psycopg.connect(board.DATABASE_URL, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        try:
            dsn = make_conninfo(board.DATABASE_URL, dbname=name)
            env = dict(os.environ, DATABASE_URL=dsn)
            cli = [sys.executable, "-X", "utf8", "index_imported.py", "--seed"]
            empty = subprocess.run(cli, env=env, capture_output=True, text=True, encoding="utf-8")
            assert empty.returncode != 0 and "python seed.py" in empty.stderr, empty.stderr
            subprocess.run([sys.executable, "-X", "utf8", "seed.py"], env=env, check=True)
            with patch.object(board, "DATABASE_URL", dsn), TemporaryDirectory() as temp:
                with patch.object(index_imported, "CACHE", Path(temp) / "vectors.sqlite3"):
                    index_imported.main(seed=True)
                    with board.db() as conn:
                        rows = conn.execute("""
                            SELECT id, post_id, vector_dims(embedding) AS dimensions
                            FROM rag_openai_chunks WHERE config=%s ORDER BY id
                        """, (index_config(),)).fetchall()
                        posts = conn.execute("""
                            SELECT p.id, p.title FROM posts p
                            JOIN seed_records s ON s.post_id=p.id
                        """).fetchall()
                        comments = conn.execute("SELECT count(*) AS n FROM comments").fetchone()["n"]
                    assert len(posts) == comments == 30
                    assert {row["post_id"] for row in rows} == {post["id"] for post in posts}
                    assert all(row["dimensions"] == 768 for row in rows)
                    repeat = StringIO()
                    with patch.object(index_imported, "embed_documents", side_effect=AssertionError("Unexpected API call")):
                        with redirect_stdout(repeat):
                            index_imported.main(seed=True)
                    assert "신규 0개 임베딩" in repeat.getvalue()
                    assert "D 색인 변경 없음" in repeat.getvalue()
                    with board.db() as conn:
                        ids = conn.execute("SELECT id FROM rag_openai_chunks ORDER BY id").fetchall()
                    assert ids == [{"id": row["id"]} for row in rows]
                    print(f"Seed corpus: {len(posts)} posts, {comments} comments, {len(rows)} vectors, 768 dimensions")
                    print(repeat.getvalue(), end="", flush=True)
                post_id = next(post["id"] for post in posts if post["title"] == "문맥 교환을 이해하는 방법")
                browser_check(post_id, screenshots)
        finally:
            admin.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(name)))


if __name__ == "__main__":
    output = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    if output:
        output.mkdir(parents=True, exist_ok=True)
    verify(output)
