import json
from datetime import datetime, timezone
from time import monotonic, sleep
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest

import app as web
import chat_agent
import rag
from board_mcp_client import StdioBoard
from llm import ModelError


POSTS = {'7': {'id': '7', 'title': 'BFS', 'body': 'Queue nodes on discovery.', 'tags': ['graphs'],
               'author': 'fixture', 'created_at': '2026-01-02T00:00:00Z', 'comments': []}}
DRAFT = {'title': 'BFS question', 'body': 'When do I mark a vertex visited?'}
HITS = [{'post_id': post_id, 'revision': 1, 'chunk_no': 0, 'title': title, 'text': body}
        for post_id, title, body in [('7', 'BFS', 'Mark on enqueue.'), ('8', 'BFS levels', 'Process levels.'),
                                      ('9', 'Graphs', 'Graph terminology.')]]


@pytest.fixture
def board(monkeypatch):
    logs, steps = [], []
    db = SimpleNamespace(agent_runs=SimpleNamespace(insert_one=logs.append),
                         agent_tool_calls=SimpleNamespace(insert_many=steps.extend),
                         posts=SimpleNamespace(find=lambda *_: [{'_id': hit['post_id'], 'revision': 1}
                                                               for hit in HITS]))
    monkeypatch.setattr(web, 'MongoClient', lambda *_a, **_k: {'isolated': db})
    monkeypatch.setattr(web, 'initialize_database', lambda _: None)
    monkeypatch.setattr(rag.RAG, 'retrieve', lambda *_a, **_k: HITS)
    monkeypatch.setattr(web.BoardDB, 'list_posts', lambda _: list(POSTS.values()))
    monkeypatch.setattr(web.BoardDB, 'get_post', lambda _, post_id: POSTS[post_id])
    app = web.create_app({'TESTING': True, 'BOARD_MONGODB_URI': 'mongodb://unused', 'BOARD_MONGODB_DB': 'isolated'})
    yield app.test_client(), app.extensions['board_mcp'], logs, steps
    app.extensions['board_mcp'].close()


def request(client, message, **extra):
    response = client.post('/api/agent/run', json={'mode': 'chat', 'message': message, **extra})
    assert response.status_code == 200
    return response.json


@pytest.mark.parametrize('has_evidence', [True, False])
def test_langchain_routes_standalone_learning_question(board, monkeypatch, has_evidence):
    client, _, logs, steps = board
    calls = []
    chat_model = chat_agent.ChatOpenAI
    question = 'LLM이 뭐야?'
    answer = 'LLM은 대규모 언어 모델입니다.'
    hits = [{**HITS[0], 'title': 'LLM 개념', 'text': answer}] if has_evidence else []

    def respond(req):
        data = json.loads(req.content)
        calls.append(data)
        return httpx.Response(200, json={'id': 'resp_example', 'object': 'response', 'created_at': 1,
            'model': 'fixture', 'status': 'completed', 'output': [{'id': 'fc_example', 'call_id': 'call_example',
            'type': 'function_call', 'name': 'semantic_search', 'arguments': '{}', 'status': 'completed'}]})

    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        monkeypatch.setattr(chat_agent, '_settings', lambda: {'OPENAI_API_KEY': 'fixture', 'OPENAI_CHAT_MODEL': 'fixture'})
        monkeypatch.setattr(chat_agent, 'ChatOpenAI', lambda **kwargs: chat_model(http_client=http, **kwargs))
        retrieved = []
        monkeypatch.setattr(rag.RAG, 'retrieve', lambda _, query: retrieved.append(query) or hits)
        monkeypatch.setattr(rag, 'generate_json', lambda *_a, **_k: {
            'answer': answer, 'source_ids': ['7', '999'], 'insufficient_evidence': False})
        result = request(client, question, history=[{'message': 'PRIVATE HISTORY'}])
    assert len(calls) == 1 and 'PRIVATE HISTORY' not in repr(calls)
    assert calls[0]['store'] is False and calls[0]['tool_choice'] == 'required'
    system_input = str(calls[0]['input'][0])
    assert '게시판을 언급하지 않아도' in system_input
    assert f'“{question}” → semantic_search' in system_input
    assert retrieved == [question]
    assert result['answer'] == (answer if has_evidence else rag.INSUFFICIENT_ANSWER)
    assert result['sources'] == ([{'post_id': '7', 'title': 'LLM 개념'}] if has_evidence else [])
    assert [item['tool'] for item in result['tools']] == ['semantic_search']
    assert question not in repr(logs + steps) and answer not in repr(logs + steps)


@pytest.mark.parametrize('message, post_id', [
    ('7번 글 댓글만 요약해줘', '7'),
    ('7번 글의 댓글을 요약해줘', '7'),
    ('7번 게시판 댓글 요약해줘', '7'),
    ('27번 게시글 댓글들 정리해줘', '27'),
])
def test_numbered_korean_comment_request_routes_to_mcp(board, monkeypatch, message, post_id):
    client, mcp, _, _ = board
    calls = []
    summary = {'source': {'post_id': post_id, 'title': 'Fixture'}, 'comment_count': 1,
               'scope': 'comments', 'body_summary': None, 'comments_summary': '댓글 의견'}
    monkeypatch.setattr(chat_agent, '_settings', lambda: pytest.fail('An explicit numbered request needs no model selection'))
    monkeypatch.setattr(mcp, 'call', lambda name, args, _: calls.append((name, args)) or summary)

    result = request(client, message)

    assert result['status'] == 'ok' and result['summary'] == summary
    assert calls == [('summarize_thread', {'post_id': post_id, 'scope': 'comments', 'run_id': result['run_id']})]


@pytest.mark.parametrize('message, selected_id, scope, expected_id', [
    ('7번 글 요약해줘', '7번 글', 'full', '7'),
    ('7번 글 본문이랑 댓글 전체 요약해줘', '7번 글', 'full', '7'),
    ('7번 글 댓글 좀 요약해 줄래?', '7번 글', 'comments', '7'),
    ('27번 게시판 댓글을 간략히 요약해줘', '27번 게시판', 'comments', '27'),
    ('글 ID 7 요약해줘', '글 ID 7', 'full', '7'),
    ('https://board.test/#post/27의 댓글 좀 요약해줘', '#post/27', 'comments', '27'),
    ('7번 글 요약해줘', '8번 글', 'full', None),
    ('7번 글 요약해줘', '글 번호는 7인 듯', 'full', None),
    ('7번 글과 8번 글을 요약해줘', '7번 글', 'full', None),
    ('7번과 8번 글을 요약해줘', '8번 글', 'full', None),
    ('7번 또는 8번 글을 요약해줘', '8번 글', 'full', None),
    ('그 글을 7 줄로 요약해줘', '7번 글', 'full', None),
    ('7번 글쓰기 연습을 요약해줘', '7', 'full', None),
    ('그 글 요약해줘', '7번 글', 'full', None),
])
def test_summary_validates_selected_id_against_current_message(board, monkeypatch, message, selected_id, scope, expected_id):
    client, mcp, _, _ = board
    calls = []
    tool_call = {'name': 'summarize_thread', 'args': {'post_id': selected_id, 'scope': scope}}
    model = SimpleNamespace(bind_tools=lambda *_a, **_k: SimpleNamespace(
        invoke=lambda _: SimpleNamespace(tool_calls=[tool_call])))
    monkeypatch.setattr(chat_agent, '_settings', lambda: {'OPENAI_API_KEY': 'fixture', 'OPENAI_CHAT_MODEL': 'fixture'})
    monkeypatch.setattr(chat_agent, 'ChatOpenAI', lambda **_: model)
    monkeypatch.setattr(mcp, 'call', lambda name, args, _: calls.append((name, args)) or {
        'source': {'post_id': args['post_id'], 'title': 'Fixture'}, 'scope': args['scope'], 'comment_count': 1})

    result = request(client, message)

    if expected_id is None:
        assert result['status'] == 'clarify' and not result['tools'] and not calls
    else:
        assert result['status'] == 'ok' and result['summary']['scope'] == scope
        assert calls == [('summarize_thread', {'post_id': expected_id, 'scope': scope, 'run_id': result['run_id']})]


@pytest.mark.parametrize('duplicate, answer', [('high', '기존 글에 댓글'), ('low', '새 글 작성')])
def test_duplicate_checks_details(board, monkeypatch, duplicate, answer):
    client, mcp, _, _ = board
    actual_body = 'Mark on enqueue.' if duplicate == 'high' else 'A queue goes in FIFO order.'
    monkeypatch.setattr(chat_agent, 'select_tool', lambda _: ('check_duplicate', DRAFT))
    monkeypatch.setattr(mcp, 'call', lambda _name, args, _: {'post': {'id': args['post_id'], 'title': 'BFS',
                                                                      'body': actual_body}, 'comments': []})

    def judge(prompt, data, **kwargs):
        assert '같은 핵심 질문의 답' in prompt
        assert len(data['details']) == 3
        return {'duplicate': duplicate, 'reason': actual_body, 'post_id': '7' if duplicate == 'high' else None}

    monkeypatch.setattr(chat_agent, 'generate_json', judge)
    result = request(client, '\n'.join(DRAFT.values()))
    assert result['duplicate'] == duplicate and answer in result['answer']
    assert result.get('target_post') == ({'post_id': '7', 'title': 'BFS'} if duplicate == 'high' else None)


def test_writing_and_missing_information(board, monkeypatch):
    client, mcp, _, _ = board
    calls = []
    monkeypatch.setattr(chat_agent, 'select_tool', lambda _: ('suggest_tags', DRAFT))
    monkeypatch.setattr(mcp, 'call', lambda name, args, _: calls.append((name, args)) or {'tags': ['BFS']})
    monkeypatch.setattr(chat_agent, 'generate_json', lambda *_a, **_k: {'title': 'When to mark BFS vertices'})
    result = request(client, '\n'.join(DRAFT.values()))
    assert result['suggested_title'] == 'When to mark BFS vertices' and result['suggested_tags'] == ['BFS']
    assert calls == [('suggest_tags', {**DRAFT, 'run_id': result['run_id']})]
    missing = request(client, '제목과 태그를 추천해줘')
    assert missing['status'] == 'clarify' and not missing['tools']
    monkeypatch.setattr(chat_agent, 'select_tool', lambda _: ('summarize_thread', {'post_id': '7', 'scope': 'comments'}))
    missing = request(client, '그 글 댓글도 요약해줘', history=[{'post_id': '7'}])
    assert missing['status'] == 'clarify' and '링크나 ID' in missing['answer'] and not missing['tools']
    assert not request(client, '그 글 댓글을 7줄로 요약해줘')['tools']
    assert len(calls) == 1


def test_actual_stdio_summary_scopes_and_search(board, monkeypatch):
    client, mcp, _, _ = board
    mcp.params.args = ['-c', '''
import board_mcp
from types import SimpleNamespace

class Board:
    db = SimpleNamespace(mcp_tool_calls=SimpleNamespace(insert_one=lambda _: None))

    def get_post(self, post_id):
        return {'id': post_id, 'title': 'Fixture', 'body': 'BODY', 'tags': ['graphs'],
                'comments': [{'body': 'OPINION'}] if post_id == '7' else []}

    def search_posts(self, keyword, tag, date_from, date_to):
        assert keyword == 'queue' and tag == 'graphs'
        assert str(date_from) == '2026-01-01' and str(date_to) == '2026-02-01'
        return [{'id': '7', 'title': 'Fixture'}]

def generate(prompt, data, **kwargs):
    return {'body_points': [data['body']] if data.get('body') else None, 'comments_summary': ', '.join(data['comments']) or None}

board_mcp.generate_json = generate
board_mcp.create_server(Board()).run()
''']
    detail = client.post('/api/agent/run', json={'mode': 'summary', 'post_id': '7'}).json
    thread = mcp.thread
    assert detail['summary']['body_summary'] == '- BODY' and detail['summary']['comments_summary'] == 'OPINION'
    assert detail['summary']['scope'] == 'full'
    monkeypatch.setattr(chat_agent, 'select_tool', lambda message: ('summarize_thread', {
        'post_id': '7' if '#post/7' in message else '8', 'scope': 'comments'}))
    comments = request(client, 'http://board.test/#post/7 댓글 요약')
    assert comments['summary']['body_summary'] is None and comments['summary']['comments_summary'] == 'OPINION'
    empty = request(client, '8번 글 댓글 요약')
    assert empty['answer'] == '아직 댓글이 없다.' and empty['summary']['comment_count'] == 0
    assert empty['summary']['comments_summary'] is None
    monkeypatch.setattr(chat_agent, 'select_tool', lambda _: ('search_posts', {
        'keyword': 'queue', 'tag': 'graphs', 'date_from': '2026-01-01', 'date_to': '2026-02-01'}))
    assert request(client, 'queue 태그와 기간으로 검색')['sources'] == [{'post_id': '7', 'title': 'Fixture'}]
    assert mcp.thread is thread and thread.is_alive()
    assert mcp.call('search_posts', {'run_id': str(uuid4())}, monotonic() + 3) == {'error': 'invalid_input'}
    monkeypatch.setattr(chat_agent, 'select_tool', lambda _: ('semantic_search', {}))
    monkeypatch.setattr(rag.RAG, 'retrieve', lambda *_: [])
    assert request(client, '근거 없는 질문')['answer'] == rag.INSUFFICIENT_ANSWER


@pytest.mark.parametrize('message, selected, intent, mcp_tools, steps_expected', [
    pytest.param('LLM이 뭐야?', ('semantic_search', {}), 'question', [], ['semantic_search'], id='semantic'),
    pytest.param('BFS 글 찾아줘', ('search_posts', {'keyword': 'BFS', 'tag': '', 'date_from': None, 'date_to': None}),
                 'question', ['search_posts'], ['search_posts'], id='search'),
    pytest.param('7번 글 요약해줘', ('summarize_thread', {'post_id': '7', 'scope': 'full'}),
                 'summary', ['summarize_thread'], ['summarize_thread'], id='summary-chat'),
    pytest.param(None, None, 'summary', ['summarize_thread'], ['summarize_thread'], id='summary-mode'),
    pytest.param('\n'.join(DRAFT.values()), ('suggest_tags', DRAFT), 'writing', ['suggest_tags'], ['suggest_tags'],
                 id='writing'),
    pytest.param('\n'.join(DRAFT.values()), ('check_duplicate', DRAFT), 'duplicate', ['get_post'] * 3,
                 ['semantic_search', 'get_post', 'get_post', 'get_post'], id='duplicate'),
])
def test_chat_tools_and_run_record_are_unchanged(board, monkeypatch, message, selected, intent, mcp_tools,
                                                 steps_expected):
    # RAG 비교가 근거 수집을 chat_agent에서 꺼내 재사용해도 AI 도우미의 도구 경로와 실행 기록은 그대로여야 한다.
    client, mcp, logs, steps = board
    calls = []
    replies = {'summarize_thread': {'source': {'post_id': '7', 'title': 'BFS'}, 'scope': 'full', 'comment_count': 0},
               'search_posts': {'posts': [{'id': '7', 'title': 'BFS'}]}, 'suggest_tags': {'tags': ['BFS']}}

    def mcp_call(name, args, _deadline):
        calls.append(name)
        assert args['run_id']
        return replies.get(name) or {'post': {'id': args['post_id'], 'title': 'BFS', 'body': 'x'}, 'comments': []}

    monkeypatch.setattr(mcp, 'call', mcp_call)
    monkeypatch.setattr(chat_agent, 'select_tool', lambda _: selected)
    monkeypatch.setattr(chat_agent, 'generate_json', lambda _prompt, _data, response_model: (
        {'title': 'T'} if response_model is chat_agent.SuggestedTitle
        else {'duplicate': 'low', 'reason': 'r', 'post_id': None}))
    monkeypatch.setattr(rag, 'generate_json', lambda *_a, **_k: {
        'answer': 'A', 'source_ids': ['7'], 'insufficient_evidence': False})

    if message is None:
        response = client.post('/api/agent/run', json={'mode': 'summary', 'post_id': '7'})
        assert response.status_code == 200
        result = response.json
    else:
        result = request(client, message)

    assert result['status'] == 'ok' and result['intent'] == intent
    assert calls == mcp_tools
    assert [step['tool'] for step in steps] == steps_expected
    assert all(step['run_id'] == result['run_id'] for step in steps)
    assert len(logs) == 1
    assert {key: logs[0][key] for key in ('_id', 'mode', 'intent', 'status', 'tool_count', 'failure_codes')} == {
        '_id': result['run_id'], 'mode': 'summary' if message is None else 'chat', 'intent': intent,
        'status': 'ok', 'tool_count': len(steps_expected), 'failure_codes': []}


def test_attempt_budget_and_retry_classification(board, monkeypatch):
    client, mcp, logs, steps = board
    calls = []
    retrievals = []
    monkeypatch.setattr(chat_agent, 'select_tool', lambda _: ('check_duplicate', DRAFT))

    def retrieve(*_a, **_k):
        retrievals.append(True)
        if len(retrievals) == 1:
            raise ModelError('model_transient', 'private error')
        return HITS

    def mcp_call(name, args, _deadline):
        calls.append((name, args))
        if args['post_id'] == '7':
            return {'error': 'post_not_found'}
        if (args['post_id'] == '8' and len(calls) == 2) or args['post_id'] == '9':
            return {'error': 'database_timeout'}
        return {'post': {'id': '8', 'title': 'BFS levels'}, 'comments': []}

    monkeypatch.setattr(rag.RAG, 'retrieve', retrieve)
    monkeypatch.setattr(mcp, 'call', mcp_call)
    result = request(client, '\n'.join(DRAFT.values()))
    assert len(retrievals) + len(calls) == len(steps) == logs[0]['tool_count'] == 6
    assert calls[1] == calls[2] and [args['post_id'] for _, args in calls] == ['7', '8', '8', '9']
    assert [item['retry'] for item in result['tools']] == [False, True, False, False, True, False]
    assert result['status'] == 'partial' and result['sources']
    assert result['failures'][-1]['error'] == 'tool_budget_exhausted'
    assert 'private error' not in repr(result) + repr(logs + steps)


def test_whole_deadline_retains_completed_search(board, monkeypatch):
    client, _, _, _ = board
    monkeypatch.setattr(chat_agent, 'DEADLINE_SECONDS', 0.25)
    monkeypatch.setattr(chat_agent, 'select_tool', lambda _: ('semantic_search', {}))
    monkeypatch.setattr(rag, 'generate_json', lambda *_a, **_k: sleep(0.7))
    start = monotonic()
    result = request(client, 'BFS?')
    assert monotonic() - start < 0.5
    assert result['status'] == 'timed_out' and result['sources'][0]['post_id'] == '7'
    assert result['failures'][0]['error'] == 'deadline_exceeded'
    assert len(result['tools']) == 1 and result['tools'][0]['status'] == 'ok'


def test_panel_current_message_and_detail_navigation(board, monkeypatch):
    from urllib.parse import urlsplit

    from playwright.sync_api import Error, expect, sync_playwright

    client, _, _, _ = board
    monkeypatch.setitem(POSTS, '8', {**POSTS['7'], 'id': '8', 'title': 'DFS'})
    pending = []

    def bridge(route):
        path = urlsplit(route.request.url).path
        if path == '/api/agent/run':
            pending.append(route)
        else:
            response = client.get(path)
            route.fulfill(status=response.status_code, content_type=response.content_type, body=response.data)

    def finish(route, **fields):
        route.fulfill(json={'status': 'ok', 'answer': '', 'sources': [], 'failures': [], 'tools': [], **fields})

    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch(channel='chrome')
        except Error as error:
            if 'distribution' in str(error) and 'not found' in str(error):
                pytest.skip('Chrome is required for the isolated browser regression')
            raise
        with browser:
            page = browser.new_page(viewport={'width': 360, 'height': 640})
            page.route('http://board.test/**', bridge)
            page.goto('http://board.test/')
            expect(page.get_by_role('banner').get_by_role('link', name='크래프톤 개념 노트')).to_be_visible()
            toggle = page.get_by_role('button', name='AI 도우미')
            panel = page.locator('#chat-panel')
            transcript = panel.get_by_role('region', name='대화 기록')
            expect(panel).to_be_hidden()
            toggle.click()
            expect(toggle).to_have_attribute('aria-expanded', 'true')
            message = panel.get_by_label('메시지')
            expect(message).to_be_focused()
            assert page.evaluate('document.documentElement.scrollWidth === innerWidth')
            message.fill('첫 질문')
            with page.expect_request('**/api/agent/run'):
                panel.get_by_role('button', name='보내기').click()
            finish(pending[0], answer='첫 답변', sources=[{'post_id': '7', 'title': 'BFS'}],
                   tools=[{'tool': 'semantic_search', 'status': 'ok'}])
            expect(transcript.get_by_text('첫 답변', exact=True)).to_be_visible()
            expect(panel.get_by_text('semantic_search · 성공')).to_be_visible()
            message.fill('그 글 댓글도 요약해줘')
            with page.expect_request('**/api/agent/run') as followup:
                panel.get_by_role('button', name='보내기').click()
            assert followup.value.post_data_json == {'mode': 'chat', 'message': '그 글 댓글도 요약해줘'}
            finish(pending[1], status='clarify', answer='게시글 링크나 ID를 보내 주세요.')
            expect(transcript.get_by_text('게시글 링크나 ID를 보내 주세요.', exact=True)).to_be_visible()
            message.press('Escape')
            expect(panel).to_be_hidden()
            expect(toggle).to_be_focused()
            toggle.click()
            expect(transcript.get_by_text('첫 답변', exact=True)).to_be_visible()
            panel.get_by_role('link', name='BFS · 글 7').click()
            expect(panel).to_be_hidden()
            expect(page.locator('#detail-title')).to_have_text('BFS')

            summary = page.get_by_role('button', name='AI 요약')
            with page.expect_request('**/api/agent/run') as first:
                summary.click()
            assert first.value.post_data_json == {'mode': 'summary', 'post_id': '7'}
            expect(summary).to_be_disabled()
            page.evaluate("location.hash = 'post/8'")
            expect(page.locator('#detail-title')).to_have_text('DFS')
            with page.expect_request('**/api/agent/run'):
                summary.click()
            finish(pending[2], summary={'scope': 'full', 'body_summary': '오래된 요약', 'comment_count': 0})
            finish(pending[3], summary={'scope': 'full', 'body_summary': '현재 글 요약', 'comment_count': 0})
            region = page.get_by_role('region', name='AI 요약 결과')
            expect(region.get_by_text('현재 글 요약')).to_be_visible()
            expect(region.get_by_text('아직 댓글이 없다.')).to_be_visible()
            expect(region.get_by_text('오래된 요약')).to_have_count(0)
            with page.expect_request('**/api/agent/run'):
                summary.click()
            finish(pending[4], status='partial', answer='요약 요청을 완료하지 못했습니다.',
                   failures=[{'tool': 'summarize_thread', 'error': 'model_timeout'}])
            expect(page.locator('#summary-status')).to_have_text('요약 요청을 완료하지 못했습니다.')
            expect(region.get_by_text('summarize_thread · 모델 응답 시간 초과')).to_be_visible()
