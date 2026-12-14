"""Run a local browser smoke test against the real app and DB."""
import threading
from werkzeug.serving import make_server
from playwright.sync_api import sync_playwright
from app import app

server = make_server("127.0.0.1", 5127, app)
threading.Thread(target=server.serve_forever, daemon=True).start()
try:
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page()
        page.goto("http://127.0.0.1:5127/")
        page.locator(".row").first.wait_for(timeout=30000)
        assert page.locator(".row").count() == 20
        page.get_by_role("button", name="더 보기").click()
        page.wait_for_function("document.querySelectorAll('.row').length >= 30")
        page.locator(".row a").first.click()
        page.locator("#comment").wait_for()
        assert page.get_by_role("button", name="AI 요약 · 준비 중").is_disabled()
        page.set_viewport_size({"width": 390, "height": 844})
        page.get_by_role("button", name="메뉴 열기").click()
        assert page.locator("#sidebar").evaluate("(e) => e.classList.contains('open')")
        page.set_viewport_size({"width": 1280, "height": 900})
        page.goto("http://127.0.0.1:5127/#/new")
        form = page.locator("#create")
        form.locator("[name=title]").fill("저장 실패 확인")
        form.locator("[name=author]").fill("tester")
        form.locator("[name=body]").fill("보존할 본문")
        page.route("**/api/posts", lambda route: route.fulfill(status=500, body="Server error"))
        form.get_by_role("button", name="게시글 저장").click()
        form.get_by_role("alert").get_by_text("요청을 처리하지 못했습니다.").wait_for()
        assert form.locator("[name=title]").input_value() == "저장 실패 확인"
        assert form.locator("[name=body]").input_value() == "보존할 본문"
        browser.close()
        print("Browser smoke: list, pagination, detail, mobile sidebar OK")
finally:
    server.shutdown()
