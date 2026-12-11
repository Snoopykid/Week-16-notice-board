"""로컬 서버와 Orca가 실행 중일 때 선택적으로 실제 화면을 검증한다."""
import json
import os
import subprocess
from urllib.parse import urlparse
from urllib.request import Request, urlopen
from uuid import uuid4

import pytest


def test_browser_write_comment_and_navigation():
    url = os.getenv('BOARD_BROWSER_URL')
    if not url:
        pytest.skip('실행 중인 로컬 데모의 BOARD_BROWSER_URL 필요')
    assert urlparse(url).hostname in {'localhost', '127.0.0.1'}
    cli = os.getenv('ORCA_CLI_COMMAND', 'orca')

    def command(*args, dialog=False):
        completed = subprocess.run([cli, *args, '--json'], capture_output=True,
                                   encoding='utf-8', timeout=30)
        result = json.loads(completed.stdout)
        if dialog:
            assert not result['ok'] and result['error']['code'] == 'browser_dialog_opened', result
            return result
        assert completed.returncode == 0 and result['ok'], result
        return result['result']

    token = uuid4().hex
    original_title = f'브라우저 검증 기록 {token}'
    edited_title = f'수정된 브라우저 기록 {token}'
    page = command('tab', 'create', '--url', url)['browserPageId']

    def browser(action, *args):
        return command(action, '--page', page, *args)

    def evaluate(expression):
        value = browser('eval', '--expression', expression)['result']
        return {'true': True, 'false': False}.get(value, value) if isinstance(value, str) else value

    try:
        browser('wait', '--selector', '.post-card')
        browser('click', '--selector', 'a[href="#write"]')
        browser('fill', '--selector', '#post-form [name="title"]', '--value', original_title)
        browser('fill', '--selector', '#post-form [name="body"]', '--value', '<img src=x onerror=alert(1)> 본문')
        browser('fill', '--selector', '#post-form [name="tags"]', '--value', '검증, 학습')
        browser('click', '--selector', '#post-form button')
        browser('wait', '--text', original_title)
        post_hash = evaluate('location.hash')
        assert post_hash.startswith('#post/')
        assert evaluate("document.querySelector('#detail-body img') === null")
        browser('click', '--selector', '#edit-post')
        assert evaluate("document.querySelector('#post-form [name=title]').value") == original_title
        browser('fill', '--selector', '#post-form [name="title"]', '--value', '취소할 제목')
        browser('click', '--selector', '#cancel-post')
        browser('wait', '--text', original_title)
        browser('click', '--selector', '#edit-post')
        browser('click', '--selector', 'a[href="#write"]')
        assert evaluate("document.querySelector('#post-form [name=title]').value") == ''
        assert evaluate("document.querySelector('#post-form button').textContent") == '기록 저장하기'
        evaluate(f"location.hash = {json.dumps(post_hash)}")
        browser('wait', '--selector', '#detail-view:not([hidden]) #edit-post')
        browser('click', '--selector', '#edit-post')
        browser('fill', '--selector', '#post-form [name="title"]', '--value', edited_title)
        browser('fill', '--selector', '#post-form [name="author"]', '--value', '수정 작성자')
        browser('click', '--selector', '#post-form button')
        browser('wait', '--text', edited_title)
        browser('fill', '--selector', '#comment-form textarea', '--value', '새로고침 후에도 남는 댓글')
        browser('click', '--selector', '#comment-form button')
        browser('wait', '--text', '새로고침 후에도 남는 댓글')
        browser('fill', '--selector', '#comment-form textarea', '--value', '두 번째 댓글')
        browser('click', '--selector', '#comment-form button')
        browser('wait', '--text', '두 번째 댓글')
        assert evaluate("document.querySelector('#comment-count').textContent") == '2'
        browser('click', '--selector', '.comment .edit-comment')
        browser('fill', '--selector', '.comment-edit-form textarea', '--value', '취소될 댓글')
        browser('click', '--selector', '.cancel-comment')
        assert evaluate("document.querySelector('.comment .body').textContent") == '새로고침 후에도 남는 댓글'
        browser('click', '--selector', '.comment .edit-comment')
        browser('fill', '--selector', '.comment-edit-form textarea', '--value', '<b>수정된 댓글</b>')
        browser('fill', '--selector', '.comment-edit-form input', '--value', '수정 댓글 작성자')
        browser('click', '--selector', '.comment-edit-form button[type="submit"]')
        browser('wait', '--text', '<b>수정된 댓글</b>')
        browser('reload')
        browser('wait', '--text', '<b>수정된 댓글</b>')
        assert evaluate("document.querySelector('.comment .body b') === null")
        assert evaluate("document.querySelector('#detail-title').textContent") == edited_title
        command('click', '--page', page, '--selector', '.delete-comment', dialog=True)
        command('dialog', 'dismiss', '--page', page)
        assert evaluate("document.querySelector('#comment-count').textContent") == '2'
        command('click', '--page', page, '--selector', '.delete-comment', dialog=True)
        command('dialog', 'accept', '--page', page)
        browser('wait', '--text', '두 번째 댓글')
        assert evaluate("document.querySelector('#comment-count').textContent") == '1'
        browser('fill', '--selector', '#comment-form textarea', '--value', '이 글의 초안')
        evaluate("location.hash = 'post/7'")
        browser('wait', '--text', 'BFS에서 방문 표시하는 시점')
        assert evaluate("document.querySelector('#comment-form textarea').value") == ''
        browser('viewport', '--width', '390', '--height', '844')
        assert evaluate('document.documentElement.scrollWidth <= innerWidth')
        browser('goto', '--url', url)
        browser('wait', '--selector', '.post-card')
        assert evaluate(f"Boolean(document.querySelector('a[href=\"{post_hash}\"]'))")
        evaluate(f"location.hash = {json.dumps(post_hash)}")
        browser('wait', '--text', edited_title)
        command('click', '--page', page, '--selector', '#delete-post', dialog=True)
        command('dialog', 'dismiss', '--page', page)
        assert evaluate('location.hash') == post_hash
        command('click', '--page', page, '--selector', '#delete-post', dialog=True)
        command('dialog', 'accept', '--page', page)
        browser('wait', '--selector', '#list-view:not([hidden]) .post-card')
        browser('reload')
        browser('wait', '--selector', '.post-card')
        assert not evaluate(f"Boolean(document.querySelector('a[href=\"{post_hash}\"]'))")
    finally:
        try:
            # 생성 응답이나 브라우저가 실패해도 이번 실행의 UUID가 있는 글만 정리한다.
            with urlopen(url.rstrip('/') + '/api/posts', timeout=10) as response:
                posts = json.load(response)['posts']
            for post in posts:
                if post['title'] in {original_title, edited_title}:
                    request = Request(url.rstrip('/') + '/api/posts/' + post['id'], method='DELETE')
                    with urlopen(request, timeout=10) as response:
                        assert json.load(response) == {'deleted': True}
        finally:
            command('tab', 'close', '--page', page)


def test_browser_failure_cleans_post_and_tab(monkeypatch):
    url = os.getenv('BOARD_BROWSER_URL')
    if not url:
        pytest.skip('실행 중인 로컬 데모의 BOARD_BROWSER_URL 필요')
    assert urlparse(url).hostname in {'localhost', '127.0.0.1'}
    cli = os.getenv('ORCA_CLI_COMMAND', 'orca')
    run = subprocess.run

    def posts():
        with urlopen(url.rstrip('/') + '/api/posts', timeout=10) as response:
            return json.load(response)['posts']

    def tabs():
        result = run([cli, 'tab', 'list', '--json'], capture_output=True, encoding='utf-8', timeout=30)
        assert result.returncode == 0, result.stdout
        return {tab['browserPageId'] for tab in json.loads(result.stdout)['result']['tabs']}

    original_posts, original_tabs = posts(), tabs()
    injected = False

    def fail_after_create(args, **kwargs):
        nonlocal injected
        result = run(args, **kwargs)
        if not injected and 'click' in args and '#post-form button' in args:
            assert result.returncode == 0, result.stdout
            injected = True
            raise RuntimeError('injected failure after create, before ID capture')
        return result

    monkeypatch.setattr(subprocess, 'run', fail_after_create)
    with pytest.raises(RuntimeError, match='injected failure after create, before ID capture'):
        test_browser_write_comment_and_navigation()
    assert injected
    assert posts() == original_posts
    assert tabs() == original_tabs
