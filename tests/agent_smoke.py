"""Day 5 real OpenAI and Chrome tests in a disposable PostgreSQL database."""

import json
from pathlib import Path
import sys
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright

from app import db
import board_agent
from rag_browser_smoke import fixture_db, start_server


def verify_limits():
    repeated = {"id": 77}
    lookup = {"items": [repeated, repeated]}
    detail = {"post": {"title": "fixture", "body": "fixture", "url": "/#/posts/77",
                      "comments": [], "next_comment_offset": None}}

    def result(data=None, error=None):
        from mcp.types import CallToolResult
        return CallToolResult(content=[], structuredContent={
            "ok": error is None, "call_id": "fixture",
            **({"error": error} if error else {"data": data}),
        })

    def route(name, _):
        if name == "search_posts":
            return result(lookup)
        if name == "get_post":
            return result(detail)
        return result(error={"code": "UPSTREAM_ERROR", "message": "테스트 도구 실패"})

    response = {"answer": "테스트제안", "duplicate_risk": "possible", "recommendation": "comment",
                "title": "테스트 제목", "source_ids": [77]}
    with patch.object(board_agent, "dispatch", side_effect=route), patch.object(
        board_agent, "generate_json", return_value=response,
    ):
        run = board_agent.run_agent("duplicate_check", "", "제목", "본문", None)
        assert run["tools"] == ["search_posts", "get_post", "suggest_tags"]
        assert any(row["status"] == "blocked" for row in run["logs"])
        assert "테스트 도구 실패" in run["answer"] and run["recommendation"] == "review"
        with patch.object(board_agent, "MAX_TOOL_CALLS", 1):
            run = board_agent.run_agent("duplicate_check", "", "제목", "본문", None)
            assert run["tools"] == ["search_posts"] and any(row["status"] == "blocked" for row in run["logs"])


def chrome(post_id, screenshot=None):
    base = "http://127.0.0.1:5128/"
    server = start_server()
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel="chrome", headless=True)
            page = browser.new_page()
            page.goto(base+"#/new")
            page.locator("[name=title]").fill("가상 오로라 관측 장치 기록 간격 질문")
            page.locator("[name=author]").fill("합성 테스트")
            page.locator("[name=body]").fill("합성 오로라 관측 장치가 몇 분마다 기록을 저장하는지 질문을 올려도 될까요?")
            page.get_by_role("button", name="AI로 점검").click()
            result = page.locator(".agent-result")
            expect(result).to_be_visible(timeout=120000)
            expect(result).to_contain_text("중복 가능성")
            expect(result).to_contain_text("다음 행동")
            expect(result).to_contain_text("search_posts")
            expect(result).to_contain_text("get_post")
            expect(result).to_contain_text("suggest_tags")
            expect(result.locator(f'a[href="#/posts/{post_id}"]')).to_be_visible()
            expect(result.get_by_text("추천 제목", exact=True)).to_be_visible()
            expect(result.get_by_text("추천 태그", exact=True)).to_be_visible()
            with db() as conn:
                assert conn.execute("SELECT count(*) AS n FROM posts").fetchone()["n"] == 1
            result.get_by_text("Agent 작업 기록", exact=True).click()
            expect(result.locator(".chat-logs li")).to_have_count(5)
            if screenshot:
                screenshot.parent.mkdir(parents=True, exist_ok=True)
                result.screenshot(path=screenshot, animations="disabled")
            page.get_by_role("button", name="제목·태그 적용").click()
            page.get_by_role("button", name="게시글 저장").click()
            expect(page.locator("#summarize")).to_be_visible()
            assert not page.url.endswith(f"#/posts/{post_id}")

            page.goto(base+f"#/posts/{post_id}")
            page.get_by_role("button", name="AI 요약").click()
            expect(result).to_contain_text("교정 카드", timeout=120000)
            expect(result).to_contain_text("get_post")

            page.goto(base+"#/new")
            page.locator("[name=title]").fill("오로라 관측 장치 만들기")
            page.locator("[name=body]").fill("가상의 장치로 기록 간격과 관측 로그를 정리한다.")
            page.get_by_role("button", name="제목·태그 추천").click()
            expect(result.get_by_text("추천 태그", exact=True)).to_be_visible(timeout=120000)

            page.goto(base+"#/agent")
            page.get_by_role("textbox", name="게시판 질문").fill("합성 오로라 관측 장치는 몇 분마다 기록을 저장하나요?")
            page.get_by_role("button", name="질문 보내기").click()
            expect(result).to_contain_text("7분", timeout=120000)
            expect(result.locator(f'a[href="#/posts/{post_id}"]')).to_be_visible()

            unanswerable = page.request.post(base+"api/agent/run", data={
                "question": "이번 주 토요일 달 표면 식당 예약 전화번호는?"
            })
            assert unanswerable.ok
            unknown = unanswerable.json()
            assert unknown["intent"] == "board_qa" and not unknown["used_source_ids"]
            assert "근거를 충분히 찾지 못했습니다" in unknown["answer"]
            with db() as conn:
                rows = conn.execute("SELECT intent, result FROM agent_runs ORDER BY id").fetchall()
                assert len(rows) == 5 and len({row["intent"] for row in rows}) == 4
                assert all(row["result"]["logs"] for row in rows)
                for row in rows:
                    result = row["result"]
                    fields = ("answer", "title", "tags", "tools", "duplicate_risk",
                              "recommendation", "used_source_ids")
                    print(json.dumps({"intent": row["intent"],
                                      **{key: result.get(key) for key in fields}},
                                     ensure_ascii=False))
            browser.close()
            print("Agent Chrome: 5 cases, 4 intents, linked evidence, manual save and stored tool logs passed")
    finally:
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    verify_limits()
    with fixture_db() as identifier:
        chrome(identifier, Path(sys.argv[1]) if len(sys.argv) > 1 else None)
