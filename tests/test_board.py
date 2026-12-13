import os
import json
from datetime import datetime, timezone
from pathlib import Path
from time import monotonic, sleep
from uuid import uuid4

import pytest
from dotenv import load_dotenv

from app import create_app
from llm import ModelError
from seed import seed_database


def store_previous_embedding(db, post_id):
    db.posts.update_one({'_id': post_id}, {'$set': {'embedding': {
        'revision': 1, 'model': 'test', 'dimensions': 1536, 'chunk_version': 1,
        'chunks': [{'chunk_no': 0, 'text': 'Previous snapshot', 'vector': [1.0] * 1536}],
    }}})


def test_seed_tags_are_readable():
    rows = json.loads(Path('seed_data.json').read_text(encoding='utf-8'))
    assert len(rows) == 32
    assert rows[6]['tags'] == ['3주차', 'BFS']
    assert all('?' not in tag for row in rows for tag in row['tags'])


@pytest.fixture
def app():
    load_dotenv()
    uri = os.getenv('BOARD_TEST_MONGODB_URI')
    if not uri:
        pytest.skip('BOARD_TEST_MONGODB_URI is required for database integration')
    if uri == os.getenv('BOARD_MONGODB_URI'):
        pytest.fail('Test URI must differ from application URI')
    name = 'board_test_' + uuid4().hex
    application = create_app({'TESTING': True, 'BOARD_MONGODB_URI': uri,
                              'BOARD_MONGODB_DB': name})
    yield application
    application.extensions['board_mcp'].close()
    application.extensions['mongo_client'].drop_database(name)
    application.extensions['mongo_client'].close()


def test_mcp_search_combines_literal_keyword_tag_and_utc_dates(app):
    client = app.test_client()
    db = app.extensions['board_db']
    mcp = app.extensions['board_mcp']
    matches = []
    for body, tags, day in [('Use C++', ['graphs'], 1), ('C is different', ['graphs'], 1),
                             ('Use C++', ['other'], 1), ('Use C++', ['graphs'], 2)]:
        post = client.post('/api/posts', json={'title': 'Fixture', 'body': body, 'tags': tags}).json['post']
        db.posts.update_one({'_id': post['id']}, {'$set': {'created_at': datetime(2026, 1, day, tzinfo=timezone.utc)}})
        matches.append(post['id'])
    run_id = str(uuid4())
    result = mcp.call('search_posts', {'keyword': 'c++', 'tag': 'graphs', 'date_from': '2026-01-01',
                                       'date_to': '2026-01-02', 'run_id': run_id}, monotonic() + 15)
    assert [post['id'] for post in result['posts']] == matches[:1]
    event = db.mcp_tool_calls.find_one({'run_id': run_id})
    assert event['tool'] == 'search_posts' and event['status'] == 'ok'
    assert 'c++' not in repr(event) and 'graphs' not in repr(event)


def test_draft_review_through_real_stdio(app, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from math import sqrt

    import draft_agent
    import rag

    mcp = app.extensions['board_mcp']
    bootstrap = """
import os
import board_mcp
from pymongo import MongoClient

def generate(instructions, data, *, response_model):
    assert data['body'] == 'private draft body'
    return response_model(tags=['BFS']).model_dump()

board_mcp.generate_json = generate
class TestBoard(board_mcp.BoardDB):
    def get_post(self, post_id):
        if post_id == '77':
            os._exit(2)
        return super().get_post(post_id)

with MongoClient(os.environ['BOARD_MONGODB_URI'], tz_aware=True) as client:
    board_mcp.create_server(TestBoard(client[os.environ['BOARD_MONGODB_DB']])).run()
"""
    mcp.params.args = ['-c', bootstrap]
    db = app.extensions['board_db']
    seed_database(db)
    db.posts.update_one({'_id': '7'}, {'$set': {'body': 'BFS traversal. ' * 130}})
    scores = {db.posts.find_one({'_id': post_id})['title']: score for post_id, score in
              [('7', 1), ('6', .99), ('8', .97), ('9', .9), ('10', .8)]}
    scores['private draft title'] = 1

    def embed(texts, *, model):
        values = [scores.get(item.split('\n', 1)[0], .2) for item in texts]
        return [[score, sqrt(1 - score ** 2)] + [0.0] * (rag.EMBEDDING_DIMENSIONS - 2)
                for score in values]

    monkeypatch.setattr(rag, 'embed', embed)

    def judge(_instructions, data, *, response_model):
        assert [item['post']['id'] for item in data['details']] == ['7', '8', '9']
        assert data['details'][0]['comments'][0] == db.posts.find_one({'_id': '7'})['comments'][0]['body']
        return response_model(duplicate='high', reason='같은 답변', title='새 제목', post_id='7').model_dump()

    monkeypatch.setattr(draft_agent, 'generate_json', judge)
    draft = {'mode': 'draft', 'post_id': '6', 'title': 'private draft title', 'body': 'private draft body'}

    def review():
        return app.test_client().post('/api/agent/run', json=draft)

    assert mcp.thread is None
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: review(), range(2)))
    thread = mcp.thread
    for response in results:
        assert response.status_code == 200
        result = response.json
        assert result['duplicate'] == 'high'
        assert result['target_post']['post_id'] == '7'
        assert result['recommendation'] == 'comment'
        assert result['suggested_title'] == '새 제목'
        assert result['suggested_tags'] == ['BFS']
        assert not result['failures']
        logs = list(db.agent_tool_calls.find({'run_id': result['run_id']}).sort('order'))
        assert [entry['tool'] for entry in logs] == [
            'semantic_search', 'get_post', 'get_post', 'get_post', 'suggest_tags']
        assert db.agent_runs.find_one({'_id': result['run_id']})['tool_count'] == 5
        assert 'private draft' not in repr(logs) + repr(db.agent_runs.find_one({'_id': result['run_id']}))
    assert results[0].json['run_id'] != results[1].json['run_id']
    assert db.posts.count_documents({}) == 32
    crash = mcp.call('get_post', {'post_id': '77', 'run_id': results[0].json['run_id']}, monotonic() + 10)
    assert crash == {'error': 'mcp_disconnected'}
    assert review().json['duplicate'] == 'high'
    assert mcp.thread is thread and thread.is_alive()
    mcp.close()
    assert not thread.is_alive()


def test_draft_budget_and_deadline(app, monkeypatch):
    import draft_agent
    import rag

    client = app.test_client()
    draft = {'mode': 'draft', 'title': 'draft title', 'body': 'draft body'}
    mcp = app.extensions['board_mcp']
    assert client.post('/api/agent/run', json={**draft, 'mode': 'chat'}).status_code == 400
    assert client.post('/api/agent/run', json={**draft, 'body': ' '}).status_code == 400
    assert mcp.thread is None
    searches = []

    def retrieve(_rag, query, **_kwargs):
        searches.append(query)
        if len(searches) == 1:
            raise ModelError('model_timeout', 'retry')
        return [{'post_id': post_id} for post_id in ('7', '8', '9')]

    calls = []

    def call(tool, arguments, _deadline):
        calls.append((tool, arguments))
        if tool == 'suggest_tags':
            return {'tags': ['BFS']}
        if len(calls) == 1:
            return {'error': 'database_timeout'}
        return {'post': {'id': arguments['post_id'], 'title': 'related'}, 'comments': []}

    monkeypatch.setattr(rag.RAG, 'retrieve', retrieve)
    monkeypatch.setattr(mcp, 'call', call)
    monkeypatch.setattr(draft_agent, 'generate_json', lambda *_args, **_kwargs: {
        'duplicate': 'low', 'title': 'suggested', 'reason': 'checked', 'post_id': None})
    result = client.post('/api/agent/run', json=draft).json
    assert searches[0] == searches[1] and calls[0] == calls[1]
    assert len(result['tools']) == 6 and result['suggested_tags'] == ['BFS']
    assert result['duplicate'] == 'hold' and result['recommendation'] is None
    assert result['failures'][-1]['error'] == 'tool_budget_exhausted'

    def slow_judgment(*_args, **_kwargs):
        sleep(2)

    monkeypatch.setattr(draft_agent, 'DEADLINE_SECONDS', 1.25)
    monkeypatch.setattr(draft_agent, 'generate_json', slow_judgment)
    started = monotonic()
    result = client.post('/api/agent/run', json=draft).json
    assert monotonic() - started < 2
    assert result['status'] == 'timed_out' and result['duplicate'] == 'hold'
    assert '시간 제한' in result['reason']
    assert len(result['related_posts']) == 3 and result['suggested_tags'] == ['BFS']


@pytest.mark.parametrize(('lookup', 'judgment', 'expected', 'reason_fragment'), [
    ('complete', 'hold', 'low', '확인한 관련 글'),
    ('empty', 'hold', 'low', '검색에서 관련 글을 찾지 못했습니다'),
    ('search_failed', 'low', 'hold', '검색을 완료하지 못했습니다'),
    ('incomplete', 'low', 'hold', '상세 내용을 모두 확인하지 못했습니다'),
    ('complete', 'model_failed', 'hold', '모델 응답을 받지 못했습니다'),
    ('complete', 'invalid_high', 'hold', '실제로 확인한 글과 일치하지 않습니다'),
    ('complete', 'high', 'high', '같은 질문에 답했습니다'),
])
def test_draft_comparison_outcome(app, monkeypatch, lookup, judgment, expected, reason_fragment):
    import draft_agent
    import rag

    def retrieve(*_args, **_kwargs):
        if lookup == 'search_failed':
            raise ModelError('model_unavailable', 'search failed')
        return [] if lookup == 'empty' else [{'post_id': '7'}]

    def call(tool, arguments, _deadline):
        if tool == 'suggest_tags':
            return {'tags': ['BFS', 'DFS']}
        if lookup == 'incomplete':
            return {'error': 'post_not_found'}
        return {'post': {'id': '7', 'title': 'BFS에서 방문 표시하는 시점'}, 'comments': []}

    def judge(_instructions, data, *, response_model):
        assert data['all_candidates_read'] is (lookup in ('complete', 'empty'))
        if judgment == 'model_failed':
            raise ModelError('model_unavailable', 'judgment failed')
        duplicate = 'high' if judgment == 'invalid_high' else judgment
        post_id = {'invalid_high': '99', 'high': '7'}.get(judgment)
        reason = '같은 질문에 답했습니다' if judgment == 'high' else '중복 근거가 부족합니다'
        return response_model(duplicate=duplicate, reason=reason, title='BFS와 DFS의 차이', post_id=post_id).model_dump()

    monkeypatch.setattr(rag.RAG, 'retrieve', retrieve)
    monkeypatch.setattr(app.extensions['board_mcp'], 'call', call)
    monkeypatch.setattr(draft_agent, 'generate_json', judge)
    result = app.test_client().post('/api/agent/run', json={
        'mode': 'draft', 'title': 'BFS', 'body': 'BFS와 DFS의 차이가 궁금합니다.',
    }).json
    assert result['duplicate'] == expected
    assert result['recommendation'] == {'low': 'new_post', 'high': 'comment', 'hold': None}[expected]
    assert reason_fragment in result['reason']


def test_draft_browser_requires_fresh_result_and_explicit_save(app):
    from urllib.parse import urlsplit

    from playwright.sync_api import Error, expect, sync_playwright

    client = app.test_client()
    checks = []
    saves = []
    result = {
        'duplicate': 'high', 'reason': '같은 답변', 'recommendation': 'comment',
        'related_posts': [{'post_id': '7', 'title': '관련 글 예시'}],
        'target_post': {'post_id': '7', 'title': '관련 글 예시'},
        'suggested_title': '추천 제목', 'suggested_tags': ['BFS'], 'tools': [], 'failures': [],
        'status': 'ok',
    }

    def route_request(route):
        path = urlsplit(route.request.url).path
        if path == '/api/agent/run':
            checks.append(route)
        else:
            data = route.request.post_data_json if route.request.method in ('POST', 'PUT') else None
            if data is not None:
                saves.append(data)
            response = client.open(path, method=route.request.method, json=data)
            route.fulfill(status=response.status_code, content_type=response.content_type, body=response.data)

    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch(channel='chrome')
        except Error as error:
            if 'distribution' in str(error) and 'not found' in str(error):
                pytest.skip('Chrome is required for the draft form regression')
            raise
        with browser:
            page = browser.new_page()
            page.route('http://board.test/**', route_request)
            page.goto('http://board.test/')
            check = page.get_by_role('button', name='AI로 점검')
            expect(check).to_be_hidden()
            page.get_by_role('link', name='+ 학습 기록 남기기').click()
            title = page.get_by_label('제목')
            title.fill('원래 제목')
            body = page.get_by_label('본문')
            body.fill('점검할 본문')
            apply = page.get_by_role('button', name='제목·태그 적용')
            with page.expect_request('**/api/agent/run'):
                check.click()
            expect(check).to_be_disabled()
            body.fill('점검 중 바뀐 본문')
            checks[0].fulfill(json=result)
            expect(apply).to_be_disabled()
            expect(page.get_by_role('link', name='관련 글 예시').first).to_have_attribute('href', '#post/7')
            expect(title).to_have_value('원래 제목')
            with page.expect_request('**/api/agent/run'):
                check.click()
            checks[1].fulfill(json=result)
            expect(apply).to_be_enabled()
            title.fill('결과가 나온 뒤에 바꾼 제목')
            expect(apply).to_be_disabled()
            with page.expect_request('**/api/agent/run'):
                check.click()
            checks[2].fulfill(json=result)
            apply.click()
            expect(title).to_have_value('추천 제목')
            expect(body).to_have_value('점검 중 바뀐 본문')
            expect(page.get_by_label('태그')).to_have_value('BFS')
            assert not saves and app.extensions['board_db'].posts.count_documents({}) == 0
            page.get_by_role('button', name='기록 저장하기').click()
            expect(page.locator('#detail-title')).to_have_text('추천 제목')
            assert len(saves) == 1 and saves[0]['tags'] == ['BFS']

            post_id = page.url.rsplit('/', 1)[-1]
            page.locator('#edit-post').click()
            expect(title).to_have_value('추천 제목')
            with page.expect_request('**/api/agent/run') as edited:
                check.click()
            assert edited.value.post_data_json['post_id'] == post_id
            checks[3].fulfill(json={**result, 'suggested_title': '수정 추천 제목'})
            apply.click()
            expect(title).to_have_value('수정 추천 제목')
            assert client.get(f'/api/posts/{post_id}').json['post']['title'] == '추천 제목'
            page.get_by_role('button', name='수정 저장하기').click()
            expect(page.locator('#detail-title')).to_have_text('수정 추천 제목')


def test_board_crud_and_seed(app):
    db = app.extensions['board_db']
    client = app.test_client()
    seed_database(db)
    seed_database(db)
    assert db.posts.count_documents({}) == 32
    detail = client.get('/api/posts/7').json['post']
    assert detail['comments'][0]['created_at'].endswith('Z')
    created = client.post('/api/posts', json={'title': '새 질문', 'body': '본문', 'tags': ['BFS']})
    assert created.status_code == 201
    post_id = created.json['post']['id']
    assert int(post_id) > 32
    assert created.json['post']['author'] == '익명'
    assert client.get('/api/posts').json['posts'][0]['id'] == post_id
    store_previous_embedding(db, post_id)
    comment = client.post(f'/api/posts/{post_id}/comments', json={'body': '추가 댓글'})
    assert comment.status_code == 201
    stored = db.posts.find_one({'_id': post_id})
    assert stored['revision'] == 2 and 'embedding' not in stored
    db.posts.delete_one({'_id': '3'})
    client.post('/api/posts/7/comments', json={'body': '보존할 댓글'})
    seed_database(db)
    assert db.posts.count_documents({}) == 33
    assert len(client.get('/api/posts/7').json['post']['comments']) == 2
    assert db.posts.find_one({'_id': post_id})['comments'][0]['body'] == '추가 댓글'
    assert int(client.post('/api/posts', json={'title': '다음', 'body': '본문', 'tags': []}).json['post']['id']) > int(post_id)


def test_invalid_or_missing_post(app):
    client = app.test_client()
    for payload in [{'title': ' ', 'body': '본문', 'tags': []},
                    {'title': '제목', 'body': '본문', 'tags': [3]},
                    {'title': '제목', 'body': '본문', 'tags': '태그'},
                    {'title': '제목', 'body': '본문', 'tags': [], 'author': 3},
                    {'title': '제목', 'body': 'x' * 4001, 'tags': []}, [], None]:
        response = client.post('/api/posts', json=payload)
        assert response.status_code == 400
        assert 'code' in response.json['error']
    for post_id, status in [('999', 404), ('01', 400), ('１', 400), ('abc', 400)]:
        assert client.get(f'/api/posts/{post_id}').status_code == status
        assert client.post(f'/api/posts/{post_id}/comments', json={'body': '댓글'}).status_code == status
    assert app.extensions['board_db'].posts.count_documents({}) == 0


def test_comment_limit(app):
    client = app.test_client()
    post = client.post('/api/posts', json={'title': '제목', 'body': '본문', 'tags': []}).json['post']
    for _ in range(100):
        assert client.post(f"/api/posts/{post['id']}/comments", json={'body': '댓글'}).status_code == 201
    assert client.post(f"/api/posts/{post['id']}/comments", json={'body': '초과'}).status_code == 409
    assert len(client.get(f"/api/posts/{post['id']}").json['post']['comments']) == 100


def test_invalid_json_and_database_failure(app, monkeypatch):
    from pymongo.errors import AutoReconnect
    from pymongo.collection import Collection

    client = app.test_client()
    for data, content_type in [('{', 'application/json'), ('{}', 'text/plain'),
                               ('x' * 131073, 'application/json')]:
        assert client.post('/api/posts', data=data, content_type=content_type).status_code == 400

    def fail(*args, **kwargs):
        raise AutoReconnect('private connection details')

    monkeypatch.setattr(Collection, 'find', fail)
    response = client.get('/api/posts')
    assert response.status_code == 500
    assert response.json['error']['code'] == 'database_error'
    assert 'private connection' not in response.text


def test_atomic_comment_limit_and_ids(app):
    from concurrent.futures import ThreadPoolExecutor
    from board_db import BoardDB, BoardError

    board = BoardDB(app.extensions['board_db'])
    with ThreadPoolExecutor(max_workers=8) as pool:
        posts = list(pool.map(lambda _: board.create_post('동시 생성', '본문', []), range(12)))
    assert len({post['id'] for post in posts}) == 12
    post_id = posts[0]['id']
    for _ in range(99):
        board.add_comment(post_id, '댓글')

    def comment(_):
        try:
            board.add_comment(post_id, '동시 댓글')
            return 201
        except BoardError as error:
            return error.status

    with ThreadPoolExecutor(max_workers=8) as pool:
        statuses = list(pool.map(comment, range(8)))
    assert statuses.count(201) == 1
    assert statuses.count(409) == 7
    assert len(board.get_post(post_id)['comments']) == 100


def test_missing_config(monkeypatch):
    monkeypatch.setattr('app.load_dotenv', lambda: None)
    monkeypatch.delenv('BOARD_MONGODB_URI', raising=False)
    monkeypatch.delenv('BOARD_MONGODB_DB', raising=False)
    with pytest.raises(ValueError, match='BOARD_MONGODB'):
        create_app()


def test_page(app):
    response = app.test_client().get('/')
    assert response.status_code == 200
    assert '<title>크래프톤 개념 노트</title>' in response.text


def test_edit_and_delete_post_and_comment(app):
    client = app.test_client()
    db = app.extensions['board_db']
    original = client.post('/api/posts', json={'title': '원래 제목', 'body': '본문', 'tags': []}).json['post']
    path = f"/api/posts/{original['id']}"
    comment = client.post(path + '/comments', json={'body': '원래 댓글'}).json['comment']
    store_previous_embedding(db, original['id'])
    response = client.put(path, json={'title': '수정 제목', 'body': '수정 본문', 'tags': ['수정'], 'author': '작성자'})
    assert response.status_code == 200
    post = response.json['post']
    assert (post['title'], post['body'], post['tags'], post['author']) == ('수정 제목', '수정 본문', ['수정'], '작성자')
    assert post['created_at'] == original['created_at']
    assert post['comments'] == [comment]
    assert post['revision'] == 3
    assert 'embedding' not in db.posts.find_one({'_id': original['id']})
    comment_path = path + '/comments/' + comment['id']
    store_previous_embedding(db, original['id'])
    response = client.put(comment_path, json={'body': '수정 댓글', 'author': '댓글 작성자'})
    assert response.status_code == 200
    assert response.json['comment'] == {**comment, 'body': '수정 댓글', 'author': '댓글 작성자'}
    stored = db.posts.find_one({'_id': original['id']})
    assert stored['revision'] == 4 and 'embedding' not in stored
    store_previous_embedding(db, original['id'])
    assert client.delete(comment_path).status_code == 200
    stored = db.posts.find_one({'_id': original['id']})
    assert stored['comments'] == [] and stored['revision'] == 5 and 'embedding' not in stored
    client.post(path + '/comments', json={'body': '함께 삭제할 댓글'})
    assert client.delete(path).status_code == 200
    assert client.get(path).status_code == 404
    assert db.posts.count_documents({}) == 0


def test_edit_delete_validation_and_missing_targets(app):
    client = app.test_client()
    post = client.post('/api/posts', json={'title': '제목', 'body': '본문', 'tags': []}).json['post']
    path = f"/api/posts/{post['id']}"
    for payload in [{'title': ' ', 'body': '본문', 'tags': []},
                    {'title': '제목', 'body': '본문', 'tags': [1]}, [],
                    {'title': '제목', 'body': 'x' * 4001, 'tags': []}]:
        assert client.put(path, json=payload).status_code == 400
    assert client.get(path).json['post'] == post
    missing_comment = path + '/comments/' + '0' * 24
    assert client.put(missing_comment, json={'body': '댓글'}).status_code == 404
    assert client.delete(missing_comment).status_code == 404
    assert client.put(missing_comment, json={'body': ' '}).status_code == 400
    for method in [client.put, client.delete]:
        kwargs = {'json': {'title': '제목', 'body': '본문', 'tags': []}} if method == client.put else {}
        assert method('/api/posts/999', **kwargs).status_code == 404
        assert method('/api/posts/01', **kwargs).status_code == 400
        assert method(path + '/comments/invalid', **kwargs).status_code == 400
    assert client.get(path).json['post'] == post
