"""Verify OpenAI RAG through Chrome with isolated synthetic data or the full index."""

from contextlib import contextmanager
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright
import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo
from werkzeug.serving import make_server

from app import app
import board_db as board
import index_imported
from rag_index import refresh_d_post


def start_server():
    server = make_server("127.0.0.1", 5128, app, threaded=True)
    Thread(target=server.serve_forever, daemon=True).start()
    return server


def ask(page, question, previous_count):
    page.get_by_role("textbox", name="질문").fill(question)
    page.get_by_role("button", name="질문 보내기").click()
    expect(page.locator(".chat-turn")).to_have_count(previous_count + 1, timeout=120000)
    return page.locator(".chat-turn").last


@contextmanager
def fixture_db():
    name = f"rag_smoke_{uuid4().hex}"
    with psycopg.connect(board.DATABASE_URL, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        try:
            with patch.object(board, "DATABASE_URL", make_conninfo(board.DATABASE_URL, dbname=name)):
                with board.db() as conn:
                    conn.execute(Path("schema.sql").read_text(encoding="utf-8"))
                    post_id = conn.execute("""
                        INSERT INTO posts(title,body,author) VALUES
                        ('합성 오로라 관측 장치','가상 장치 오로라는 기록을 7분마다 저장한다.','테스트')
                        RETURNING id
                    """).fetchone()["id"]
                    conn.execute("""INSERT INTO imported_posts(post_id,forum_url,source_date)
                                    VALUES (%s,'https://example.invalid/synthetic','2026-12-15')""",
                                 (post_id,))
                with TemporaryDirectory() as temporary:
                    with patch.object(index_imported, "CACHE", Path(temporary)/"vectors.sqlite3"):
                        index_imported.main()
                assert refresh_d_post(post_id) == (1, 0)
                with board.db() as conn:
                    conn.execute("""INSERT INTO comments(post_id,author,body)
                                    VALUES (%s,'테스트','첫 댓글은 파란색 교정 카드를 챙기라고 제안한다.')""",
                                 (post_id,))
                assert refresh_d_post(post_id) == (2, 1)
                assert refresh_d_post(post_id) == (2, 0)
                yield post_id
        finally:
            admin.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(name)))


def browser_fixture(post_id):
    base = "http://127.0.0.1:5128/"
    server = start_server()
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel="chrome", headless=True)
            page = browser.new_page()
            page.goto(base)
            page.get_by_role("link", name="새 채팅").click()
            expect(page.locator(".chat-scope")).to_contain_text("게시글 1개")
            first = ask(page, "합성 오로라 관측 장치는 몇 분마다 기록을 저장하나요?", 0)
            expect(first.locator(f'a[href="/#/posts/{post_id}"]')).to_be_visible()
            href = first.locator(f'a[href="/#/posts/{post_id}"]').get_attribute("href")
            chat_url = page.url
            second = ask(page, "그 글에서 첫 댓글이 제안한 내용을 한 문장으로 정리해 줘.", 1)
            expect(second.locator(f'a[href="/#/posts/{post_id}"]')).to_be_visible()
            expect(second.locator(".chat-answer")).to_contain_text("교정 카드")
            second.get_by_text("작업 기록", exact=True).click()
            expect(second.get_by_text("이전 대화 1턴 참고")).to_be_visible()
            rewritten = second.locator(".chat-query").inner_text()
            recorded_steps = second.locator(".chat-logs li").all_text_contents()
            assert rewritten != "그 글에서 첫 댓글이 제안한 내용을 한 문장으로 정리해 줘."
            expect(second.get_by_text("출처 검증", exact=False)).to_be_visible()
            third = ask(page, "이번 주 토요일 달 표면의 식당 예약 번호가 무엇인가요?", 2)
            expect(third.get_by_text("현재 색인된 게시글에서 답변할 근거를 충분히 찾지 못했습니다.")).to_be_visible()
            expect(third.locator(".chat-sources a")).to_have_count(0)
            server.shutdown()
            server.server_close()
            server = start_server()
            page.goto(base)
            page.locator(f'#chat-history a[href="{chat_url.split(base)[-1]}"]').click()
            expect(page.locator(".chat-turn")).to_have_count(3)
            second = page.locator(".chat-turn").nth(1)
            second.get_by_text("작업 기록", exact=True).click()
            expect(second.locator(".chat-query")).to_have_text(rewritten)
            expect(second.get_by_text("이전 대화 1턴 참고")).to_be_visible()
            assert second.locator(".chat-logs li").all_text_contents() == recorded_steps
            page.locator(f'.chat-turn a[href="{href}"]').first.click()
            expect(page.locator("#comment")).to_be_visible()
            browser.close()
            print("Chrome: cited answer, follow-up, insufficient evidence, server restart and restored logs, link passed")
    finally:
        server.shutdown()
        server.server_close()


def full_index():
    base = "http://127.0.0.1:5128/"
    server = start_server()
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel="chrome", headless=True)
            page = browser.new_page()
            page.goto(base+"#/chat")
            expect(page.locator(".chat-scope")).to_contain_text("수집 게시글 전체를 포함한")
            assert "테스트 댓글" not in page.locator(".chat-scope").inner_text()
            first = ask(page, "게시글 제목이 'mini GPT 구현'인 글을 찾아서, 어떤 구현을 다루는지 간단히 알려줘.", 0)
            source = first.locator('a[href="/#/posts/34"]')
            expect(source).to_be_visible()
            expect(source).to_have_text("mini GPT 구현")
            assert "테스트 댓글 근거" not in first.inner_text()
            source.click()
            expect(page.locator("#comment")).to_be_visible()
            assert page.url.endswith("#/posts/34")
            page.goto(base+"#/chat")
            aggregate = ask(page, "가장 많은 포럼을 작성한 사람의 이름을 알려줘.", 0)
            expected = "현재 색인된 게시글에서 답변할 근거를 충분히 찾지 못했습니다."
            expect(aggregate.locator(".chat-answer")).to_contain_text("게시판 전체")
            expect(aggregate.locator(".chat-answer")).to_contain_text("작성한 글은")
            expect(aggregate.locator(".chat-sources a")).to_have_count(0)
            page.goto(base+"#/chat")
            total = ask(page, "전체 글은 몇 개야?", 0)
            expect(total.locator(".chat-answer")).to_contain_text("게시판 전체 글은")
            page.goto(base+"#/chat")
            author = ask(page, "윤진훈 님은 글을 몇 개 썼어?", 0)
            expect(author.locator(".chat-answer")).to_contain_text("윤진훈 님의 작성자 표기로 등록된 글은")
            page.goto(base+"#/chat")
            longest = ask(page, "가장 긴 글은 어떤 글이야?", 0)
            expect(longest.locator(".chat-answer")).to_contain_text("공백과 줄바꿈을 포함해")
            expect(longest.locator(".chat-sources a").first).to_be_visible()
            page.goto(base+"#/chat")
            unknown = ask(page, "이번 주 토요일 달 표면의 식당 예약 번호가 무엇인가요?", 0)
            expect(unknown.locator(".chat-answer")).to_have_text(expected)
            expect(unknown.locator(".chat-sources a")).to_have_count(0)
            browser.close()
            print("Chrome: full-index scope, real citation, author aggregation and unrelated abstention passed")
    finally:
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    if "--full-index" in sys.argv:
        full_index()
    else:
        with fixture_db() as post_id:
            browser_fixture(post_id)
