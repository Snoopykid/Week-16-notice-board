import json
import threading
from types import SimpleNamespace
from unittest.mock import MagicMock
from urllib.parse import urlsplit

import httpx
from openai import APITimeoutError, OpenAIError
from pydantic import BaseModel
import pytest

import chat_agent
import llm
import rag
from board_db import BoardDB
from llm import ModelError
from seed import seed_database
from test_board import app


OPENAI_URL = 'https://api.openai.com/v1'
GEMINI_URL = 'https://generativelanguage.googleapis.com/v1beta/openai/'
MARKER = 'QUEUE-EVIDENCE-MARKER'
QUESTION = 'BFS에서 큐에 넣을 때 방문 체크를 하는 이유는?'
CELLS = {('gpt', True), ('gpt', False), ('gemini', True), ('gemini', False)}
SETTINGS = {'OPENAI_API_KEY': 'gpt-secret', 'OPENAI_CHAT_MODEL': 'test-gpt',
            'GEMINI_API_KEY': 'gemini-secret', 'GEMINI_CHAT_MODEL': 'test-gemini'}
DRAFT = {'title': 'BFS 방문 체크 질문', 'body': '큐에 넣을 때 방문 표시를 해야 하나요?'}
# 명세 3절은 intent를 "선택된 요청 종류"로만 정한다. 도구 이름과 AI 도우미의 intent 값을 모두 받는다.
INTENTS = {'semantic_search': {'semantic_search', 'question'}, 'search_posts': {'search_posts', 'question'},
           'summarize_thread': {'summarize_thread', 'summary'}, 'suggest_tags': {'suggest_tags', 'writing'},
           'check_duplicate': {'check_duplicate', 'duplicate'}, 'clarify': {'clarify', None}}
LOG_COLLECTIONS = {'agent_runs', 'agent_tool_calls', 'mcp_tool_calls'}


class Answer(BaseModel):
    answer: str
    count: int


def vector():
    return [1.0] + [0.0] * 1535


def completion(content):
    message = SimpleNamespace(content=content, refusal=None, role='assistant')
    return SimpleNamespace(choices=[SimpleNamespace(finish_reason='stop', index=0, message=message)])


def message_text(kwargs):
    return '\n'.join(str(item.get('content')) for item in kwargs.get('messages', []))


@pytest.fixture
def providers(monkeypatch):
    """OpenAI SDK 모의. generate_chat_json → _request → OpenAI(api_key, base_url) 경로를 그대로 탄다.
    API 키로 공급자를, 근거 본문 표식으로 RAG 칸을 구분한다."""
    state = SimpleNamespace(calls=[], factory_calls=[], queries=[], ids=[], respond=None)

    def default(provider, rag_cell, kwargs):
        return completion(json.dumps({'answer': f'{provider} answer', 'source_ids': ['99', *state.ids],
                                      'insufficient_evidence': False}))

    def factory(**options):
        state.factory_calls.append(options)
        provider = {'gpt-secret': 'gpt', 'gemini-secret': 'gemini'}[options['api_key']]
        client = MagicMock()
        client.__enter__.return_value = client

        def create(**kwargs):
            rag_cell = MARKER in message_text(kwargs)
            state.calls.append((provider, rag_cell, kwargs))
            return (state.respond or default)(provider, rag_cell, kwargs)

        client.chat.completions.create.side_effect = create
        return client

    monkeypatch.setattr(llm, 'OpenAI', factory)
    monkeypatch.setattr(llm, 'dotenv_values', lambda *args: {})
    for name, value in SETTINGS.items():
        monkeypatch.setenv(name, value)
    monkeypatch.delenv('OPENAI_EMBEDDING_MODEL', raising=False)
    return state


@pytest.fixture
def models(app, providers, monkeypatch):
    """임베딩·검색·도구 선택 모의. 도구 선택은 실제 chat_agent.select_tool을 타고 LangChain 모델만 바꾼다."""
    providers.embedded, providers.retrieved, providers.selections = [], [], []
    providers.tool, providers.selection_error = ('semantic_search', {}), None

    def embed(texts, **kwargs):
        providers.embedded.extend(texts)
        providers.queries.extend(text for text in texts if text == QUESTION)
        return [vector() for _ in texts]

    original_retrieve = rag.RAG.retrieve

    def retrieve(self, text, k=4):
        providers.retrieved.append(text)
        return original_retrieve(self, text, k)

    def invoke(messages):
        providers.selections.append(messages)
        if providers.selection_error:
            raise providers.selection_error
        name, args = providers.tool
        return SimpleNamespace(tool_calls=[{'name': name, 'args': args}] if name else [])

    selector = SimpleNamespace(bind_tools=lambda *_a, **_k: SimpleNamespace(invoke=invoke))
    monkeypatch.setattr(rag, 'embed', embed)
    monkeypatch.setattr(rag.RAG, 'retrieve', retrieve)
    monkeypatch.setattr(chat_agent, 'ChatOpenAI', lambda **_: selector)
    return providers


def board(app):
    return BoardDB(app.extensions['board_db'])


def add_post(app, models, body=f'{MARKER} 큐에 넣을 때 방문 표시를 해야 중복 삽입을 막는다.'):
    created = board(app).create_post('BFS 방문 체크', body, [])
    models.ids.append(created['id'])
    return created


@pytest.fixture
def post(app, models):
    return add_post(app, models)


def numbered_posts(app):
    """실제 시드 32개 글을 넣고 7번 글만 표식 본문·댓글로 바꾼다. 나머지 글은 의미 검색이면 잡힐 수 있는 글이다."""
    db = app.extensions['board_db']
    seed_database(db)
    seeded = db.posts.find_one({'_id': '7'})
    board(app).update_post('7', seeded['title'], f'{MARKER} TARGET-BODY', seeded['tags'])
    board(app).add_comment('7', f'{MARKER} TARGET-COMMENT')
    target = db.posts.find_one({'_id': '7'})
    others = [post['body'][:30] for post in db.posts.find({'_id': {'$ne': '7'}})]
    assert len(others) == 31
    return {'id': '7', 'title': target['title'], 'revision': target['revision'], 'others': others}


def compare(app, question=QUESTION):
    return app.test_client().post('/api/rag/compare', json={'question': question})


def retry(app, model, rag_cell, evidence, question=QUESTION):
    return app.test_client().post('/api/rag/compare/cell', json={
        'question': question, 'model': model, 'rag': rag_cell, 'evidence': evidence})


def first_evidence(app):
    response = compare(app)
    assert response.status_code == 200, response.get_data(as_text=True)
    return response.json['evidence']


def cells(body):
    assert len(body['cells']) == 4
    result = {(cell['model'], cell['rag']): cell for cell in body['cells']}
    assert set(result) == CELLS
    return result


def assert_ok(cell):
    assert cell['status'] == 'ok' and cell['error'] is None


def assert_failed(cell, code=None):
    assert cell['status'] == 'failed'
    assert set(cell['error']) == {'code', 'message'} and cell['error']['message']
    if code:
        assert cell['error']['code'] == code


def assert_untouched(models):
    assert models.calls == [] and models.factory_calls == [] and models.queries == []
    assert models.selections == [] and models.retrieved == [] and models.embedded == []


def assert_no_cells(body):
    assert body.get('cells', []) == []


def assert_whole_post_evidence(body, target, scope):
    assert body['evidence'] == [{'post_id': target['id'], 'revision': target['revision'], 'chunk_no': None,
                                 'scope': scope, 'title': target['title']}]


def mcp_tools(app):
    return [(call['tool'], call['post_id']) for call in app.extensions['board_db'].mcp_tool_calls.find()]


@pytest.mark.parametrize('provider, url, key, model', [
    ('gpt', OPENAI_URL, 'gpt-secret', 'test-gpt'), ('gemini', GEMINI_URL, 'gemini-secret', 'test-gemini')])
def test_generate_chat_json_uses_provider_settings(providers, provider, url, key, model):
    providers.respond = lambda *args: completion('{"answer":"확인","count":1}')
    result = llm.generate_chat_json(provider, '지시', {'질문': '👋'}, response_model=Answer)
    assert result == {'answer': '확인', 'count': 1}
    assert [(options['api_key'], options['base_url']) for options in providers.factory_calls] == [(key, url)]
    assert providers.factory_calls[0]['timeout'] <= llm.TIMEOUT
    kwargs = providers.calls[0][2]
    assert kwargs['model'] == model
    assert kwargs['response_format'] == {'type': 'json_object'}
    assert '👋' in message_text(kwargs)


@pytest.mark.parametrize('provider, missing', [
    ('gpt', 'OPENAI_API_KEY'), ('gpt', 'OPENAI_CHAT_MODEL'),
    ('gemini', 'GEMINI_API_KEY'), ('gemini', 'GEMINI_CHAT_MODEL')])
def test_generate_chat_json_missing_settings(providers, monkeypatch, provider, missing):
    monkeypatch.delenv(missing)
    with pytest.raises(ModelError) as captured:
        llm.generate_chat_json(provider, '지시', {}, response_model=Answer)
    assert captured.value.code == 'model_not_configured'
    assert providers.factory_calls == []


def test_compare_page_and_board_button(app):
    client = app.test_client()
    page = client.get('/rag/compare')
    assert page.status_code == 200
    assert page.mimetype == 'text/html'
    board_page = client.get('/').get_data(as_text=True)
    assert '/rag/compare' in board_page and 'RAG 비교' in board_page


def test_four_cells_share_one_search(app, models, post):
    response = compare(app)
    assert response.status_code == 200, response.get_data(as_text=True)
    assert response.json['intent'] in INTENTS['semantic_search'] and response.json['notice'] is None
    assert response.json['evidence'] == [{'post_id': post['id'], 'revision': post['revision'], 'chunk_no': 0,
                                          'scope': 'full', 'title': post['title']}]
    assert len(models.selections) == 1 and models.retrieved == [QUESTION]
    assert models.queries == [QUESTION]
    assert sorted((provider, rag_cell) for provider, rag_cell, _ in models.calls) == sorted(CELLS)

    for (model, rag_cell), cell in cells(response.json).items():
        assert_ok(cell)
        assert cell['model_name'] == f'test-{model}'
        assert cell['answer'] == f'{model} answer'
        assert [source['post_id'] for source in cell['sources']] == ([post['id']] if rag_cell else [])


@pytest.mark.parametrize('question', ['7번 게시글 요약해줘', 'http://127.0.0.1:5000/#post/7 요약해줘'])
def test_numbered_post_uses_only_that_post(app, models, question):
    # 회귀: "7번 게시글 요약해줘"에 다른 글의 조각 4개가 근거로 잡혔다. 번호·링크가 있으면 의미 검색을 하지 않는다.
    target = numbered_posts(app)
    assert target['id'] == '7'
    models.ids.append(target['id'])  # 모의 모델이 근거 밖 '99'와 실제 근거 '7'을 함께 출처로 낸다.
    models.tool = ('summarize_thread', {'post_id': '7', 'scope': 'full'})
    response = compare(app, question)
    assert response.status_code == 200, response.get_data(as_text=True)
    assert response.json['intent'] in INTENTS['summarize_thread'] and response.json['notice'] is None
    assert_whole_post_evidence(response.json, target, 'full')
    assert models.retrieved == [] and models.embedded == []
    assert sorted((provider, rag_cell) for provider, rag_cell, _ in models.calls) == sorted(CELLS)
    for provider, rag_cell, kwargs in models.calls:
        text = message_text(kwargs)
        assert not any(other in text for other in target['others'])
        if rag_cell:
            assert 'TARGET-BODY' in text and 'TARGET-COMMENT' in text
    for (model, rag_cell), cell in cells(response.json).items():
        assert_ok(cell)
        assert [source['post_id'] for source in cell['sources']] == (['7'] if rag_cell else [])
    assert mcp_tools(app) == [('get_post', '7')]


def test_comment_summary_uses_comments_only(app, models):
    target = numbered_posts(app)
    response = compare(app, '7번 글 댓글만 요약해줘')
    assert response.status_code == 200, response.get_data(as_text=True)
    assert models.selections == []  # 번호가 붙은 댓글 요약은 AI 도우미처럼 규칙으로 고른다.
    assert response.json['intent'] in INTENTS['summarize_thread']
    assert_whole_post_evidence(response.json, target, 'comments')
    assert models.retrieved == [] and models.embedded == []
    rag_inputs = [message_text(kwargs) for _, rag_cell, kwargs in models.calls if rag_cell]
    assert len(rag_inputs) == 2
    for text in rag_inputs:
        assert 'TARGET-COMMENT' in text and 'TARGET-BODY' not in text
    assert mcp_tools(app) == [('get_post', '7')]


def test_missing_post_number_skips_rag_cells(app, models):
    numbered_posts(app)
    models.tool = ('summarize_thread', {'post_id': '99', 'scope': 'full'})
    response = compare(app, '99번 게시글 요약해줘')
    assert response.status_code == 200, response.get_data(as_text=True)
    assert response.json['evidence'] == []
    assert '99번 게시글이 없습니다' in response.json['notice']
    assert models.retrieved == [] and models.embedded == []
    assert sorted((provider, rag_cell) for provider, rag_cell, _ in models.calls) == [
        ('gemini', False), ('gpt', False)]
    for (model, rag_cell), cell in cells(response.json).items():
        assert_ok(cell)
        assert cell['sources'] == []
        if rag_cell:
            assert '99번 게시글이 없습니다' in cell['answer']
        else:
            assert cell['answer'] == f'{model} answer'


@pytest.mark.parametrize('question, tool, notice', [
    pytest.param('오늘 날씨 알려줘', ('clarify', {'missing': 'intent'}),
                 '게시판 질문, 중복 확인, 글쓰기 도움, 댓글 요약 중 필요한 요청을 알려 주세요.', id='intent'),
    pytest.param('그 글 요약해줘', ('clarify', {'missing': 'post'}), chat_agent.POST_PROMPT, id='post'),
    pytest.param('제목 추천해줘', ('clarify', {'missing': 'draft'}), chat_agent.DRAFT_PROMPT, id='draft'),
    pytest.param('7번 글 요약해줘', ('summarize_thread', {'post_id': '8', 'scope': 'full'}),
                 chat_agent.POST_PROMPT, id='post-id-not-in-message'),
    pytest.param('태그 추천해줘', ('suggest_tags', DRAFT), chat_agent.DRAFT_PROMPT, id='draft-not-in-message'),
])
def test_clarify_calls_no_cell(app, models, post, question, tool, notice):
    models.tool = tool
    response = compare(app, question)
    assert response.status_code == 200, response.get_data(as_text=True)
    assert response.json['notice'] == notice
    assert response.json['evidence'] == []
    assert_no_cells(response.json)
    assert models.calls == [] and models.factory_calls == []
    assert models.retrieved == [] and models.embedded == []
    assert mcp_tools(app) == []


@pytest.mark.parametrize('failure', ['api_error', 'no_tool', 'unknown_tool'])
def test_tool_selection_failure_returns_503(app, models, post, failure):
    if failure == 'api_error':
        models.selection_error = OpenAIError('selection failed')
    else:
        models.tool = (None, {}) if failure == 'no_tool' else ('delete_posts', {})
    response = compare(app)
    assert response.status_code == 503, response.get_data(as_text=True)
    assert response.json['error']['code']
    assert len(models.selections) == 1
    assert models.calls == [] and models.retrieved == [] and models.embedded == []
    assert mcp_tools(app) == []


def test_search_posts_evidence_is_up_to_ten_posts(app, models):
    for number in range(11):
        board(app).create_post(f'{MARKER} KW-SEARCH {number}', f'검색 대상 본문 {number}', [])
    models.tool = ('search_posts', {'keyword': 'KW-SEARCH', 'tag': '', 'date_from': None, 'date_to': None})
    response = compare(app, 'KW-SEARCH 글 찾아줘')
    assert response.status_code == 200, response.get_data(as_text=True)
    assert response.json['intent'] in INTENTS['search_posts']
    evidence = response.json['evidence']
    assert len(evidence) == 10 and len({item['post_id'] for item in evidence}) == 10
    assert all(item['chunk_no'] is None and item['scope'] == 'full' for item in evidence)
    assert models.retrieved == [] and models.embedded == []
    assert len(models.calls) == 4
    assert [name for name, _ in mcp_tools(app)] == ['search_posts']


@pytest.mark.parametrize('name', ['suggest_tags', 'check_duplicate'])
def test_draft_request_evidence_is_up_to_three_posts(app, models, name):
    for number in range(5):
        add_post(app, models, f'{MARKER} 초안과 비슷한 글 {number}')
    models.tool = (name, DRAFT)
    response = compare(app, f"{DRAFT['title']}\n{DRAFT['body']}")
    assert response.status_code == 200, response.get_data(as_text=True)
    assert response.json['intent'] in INTENTS[name]
    assert models.retrieved == [f"{DRAFT['title']}\n{DRAFT['body']}"]
    evidence = response.json['evidence']
    assert len(evidence) == 3 and len({item['post_id'] for item in evidence}) == 3
    assert all(item['chunk_no'] is None and item['scope'] == 'full' for item in evidence)
    assert sorted(mcp_tools(app)) == sorted(('get_post', item['post_id']) for item in evidence)
    assert sorted((provider, rag_cell) for provider, rag_cell, _ in models.calls) == sorted(CELLS)


def test_models_share_instructions_and_settings(app, models, post):
    assert compare(app).status_code == 200
    by_cell = {(provider, rag_cell): kwargs for provider, rag_cell, kwargs in models.calls}
    for rag_cell in (True, False):
        gpt, gemini = by_cell['gpt', rag_cell], by_cell['gemini', rag_cell]
        assert (gpt['model'], gemini['model']) == ('test-gpt', 'test-gemini')
        assert {k: v for k, v in gpt.items() if k != 'model'} == {
            k: v for k, v in gemini.items() if k != 'model'}
        assert gpt['response_format'] == {'type': 'json_object'}
    assert by_cell['gpt', True]['messages'] != by_cell['gpt', False]['messages']
    assert {(options['api_key'], options['base_url']) for options in models.factory_calls} == {
        ('gpt-secret', OPENAI_URL), ('gemini-secret', GEMINI_URL)}


def test_cells_are_called_concurrently(app, models, post):
    barrier = threading.Barrier(4, timeout=5)

    def respond(provider, rag_cell, kwargs):
        barrier.wait()  # 순차 호출이면 4개가 모이지 않아 BrokenBarrierError로 칸이 실패한다.
        return completion(json.dumps({'answer': 'ok', 'source_ids': [], 'insufficient_evidence': False}))

    models.respond = respond
    response = compare(app)
    assert response.status_code == 200
    for cell in response.json['cells']:
        assert_ok(cell)


def test_results_are_not_stored(app, models, post):
    db = app.extensions['board_db']

    def counts():
        return {name: db[name].count_documents({}) for name in db.list_collection_names()}

    before = counts()
    assert compare(app).status_code == 200
    after = counts()
    assert {k: v for k, v in after.items() if k not in LOG_COLLECTIONS} == {
        k: v for k, v in before.items() if k not in LOG_COLLECTIONS}
    assert after.get('agent_runs', 0) == before.get('agent_runs', 0) + 1
    logged = repr([list(db[name].find()) for name in LOG_COLLECTIONS])
    assert 'gpt answer' not in logged and 'gemini answer' not in logged and QUESTION not in logged


def test_compare_run_is_logged(app, models):
    numbered_posts(app)
    models.tool = ('summarize_thread', {'post_id': '7', 'scope': 'full'})
    assert compare(app, '7번 게시글 요약해줘').status_code == 200
    db = app.extensions['board_db']
    runs = list(db.agent_runs.find())
    assert len(runs) == 1
    run = runs[0]
    assert run['mode'] == 'compare' and run['intent'] in INTENTS['summarize_thread'] and run['status'] == 'ok'
    calls = list(db.mcp_tool_calls.find())
    assert [(call['run_id'], call['tool'], call['post_id']) for call in calls] == [(run['_id'], 'get_post', '7')]
    assert all(step['run_id'] == run['_id'] for step in db.agent_tool_calls.find())
    assert run['tool_count'] == db.agent_tool_calls.count_documents({'run_id': run['_id']})
    page = app.test_client().get(f"/logs?run={run['_id']}").get_data(as_text=True)
    assert 'compare' in page and 'get_post' in page


def test_no_evidence_still_calls_every_cell(app, models):
    response = compare(app)
    assert response.status_code == 200
    assert response.json['evidence'] == []
    assert len(models.calls) == 4
    for cell in response.json['cells']:
        assert_ok(cell)
        assert cell['sources'] == []


@pytest.mark.parametrize('endpoint', ['compare', 'cell'])
@pytest.mark.parametrize('question', [None, 7, {'$ne': ''}, '', ' ', 'a' * 1001])
def test_invalid_question_calls_no_model(app, models, endpoint, question):
    response = (compare(app, question) if endpoint == 'compare'
                else retry(app, 'gpt', False, [], question))
    assert response.status_code == 400
    assert response.json['error']['code'] == 'invalid_input'
    assert_untouched(models)


def test_longest_question_is_accepted(app, models):
    assert compare(app, 'a' * 1000).status_code == 200
    assert len(models.calls) == 4


@pytest.mark.parametrize('failure', ['embedding', 'get_post', 'search_posts'])
def test_evidence_failure_calls_no_model(app, models, post, monkeypatch, failure):
    if failure == 'embedding':
        def fail(texts, **kwargs):
            raise ModelError('model_timeout', 'Timed out')

        monkeypatch.setattr(rag, 'embed', fail)
        question = QUESTION
    else:
        models.tool = (('summarize_thread', {'post_id': post['id'], 'scope': 'full'}) if failure == 'get_post'
                       else ('search_posts', {'keyword': 'BFS', 'tag': '', 'date_from': None, 'date_to': None}))
        monkeypatch.setattr(app.extensions['board_mcp'], 'call',
                            lambda *_args: {'error': 'database_error'})
        question = f"{post['id']}번 게시글 요약해줘" if failure == 'get_post' else 'BFS 글 찾아줘'
    response = compare(app, question)
    assert 500 <= response.status_code < 600, response.get_data(as_text=True)
    assert response.json['error']['code']
    assert_no_cells(response.json)
    assert models.calls == []


@pytest.mark.parametrize('missing', ['OPENAI_API_KEY', 'OPENAI_CHAT_MODEL'])
def test_unconfigured_gpt_fails_tool_selection(app, models, post, monkeypatch, missing):
    # 주인님 결정(2026-12-14): 도구 선택이 GPT 설정을 쓰므로 GPT 설정 누락은 도구 선택 실패로 전체 503이다.
    monkeypatch.delenv(missing)
    response = compare(app)
    assert response.status_code == 503, response.get_data(as_text=True)
    assert response.json['error']['code']
    assert_no_cells(response.json)
    assert models.calls == [] and models.retrieved == [] and models.embedded == []
    assert mcp_tools(app) == []


@pytest.mark.parametrize('missing, failed', [('GEMINI_API_KEY', 'gemini'), ('GEMINI_CHAT_MODEL', 'gemini')])
def test_unconfigured_model_fails_only_its_cells(app, models, post, monkeypatch, missing, failed):
    monkeypatch.delenv(missing)
    response = compare(app)
    assert response.status_code == 200
    for (model, _), cell in cells(response.json).items():
        if model == failed:
            assert_failed(cell, 'model_not_configured')
        else:
            assert_ok(cell)
            assert cell['answer'] == f'{model} answer'
    assert {provider for provider, _, _ in models.calls} == {'gpt', 'gemini'} - {failed}


@pytest.mark.parametrize('failure', ['timeout', 'invalid_json'])
def test_one_cell_failure_keeps_other_cells(app, models, post, failure):
    def respond(provider, rag_cell, kwargs):
        if (provider, rag_cell) == ('gemini', True):
            if failure == 'timeout':
                raise APITimeoutError(request=httpx.Request('POST', GEMINI_URL))
            return completion('not json')
        return completion(json.dumps({'answer': f'{provider} answer', 'source_ids': [],
                                      'insufficient_evidence': False}))

    models.respond = respond
    response = compare(app)
    assert response.status_code == 200
    result = cells(response.json)
    assert_failed(result.pop(('gemini', True)), 'model_timeout' if failure == 'timeout' else None)
    for cell in result.values():
        assert_ok(cell)
        assert cell['answer']


@pytest.mark.parametrize('rag_cell', [True, False])
def test_retry_uses_stored_evidence_not_browser_text(app, models, post, rag_cell):
    evidence = first_evidence(app)
    models.calls.clear()
    models.queries.clear()
    models.selections.clear()
    forged = [{**item, 'text': 'FORGED-EVIDENCE', 'title': 'FORGED-TITLE'} for item in evidence]

    response = retry(app, 'gemini', rag_cell, forged)
    assert response.status_code == 200, response.get_data(as_text=True)
    assert set(response.json) == {'cell'}
    assert models.queries == [] and models.selections == []
    assert [(provider, flag) for provider, flag, _ in models.calls] == [('gemini', rag_cell)]
    assert 'FORGED' not in message_text(models.calls[0][2])
    cell = response.json['cell']
    assert (cell['model'], cell['rag'], cell['model_name']) == ('gemini', rag_cell, 'test-gemini')
    assert_ok(cell)
    assert [source['post_id'] for source in cell['sources']] == ([post['id']] if rag_cell else [])


@pytest.mark.parametrize('scope', ['full', 'comments'])
def test_retry_reads_whole_post_evidence(app, models, scope):
    created = add_post(app, models, f"BODY-ONLY-TEXT {MARKER if scope == 'full' else ''}")
    board(app).add_comment(created['id'], f'{MARKER} COMMENT-TEXT')
    revision = app.extensions['board_db'].posts.find_one({'_id': created['id']})['revision']
    evidence = [{'post_id': created['id'], 'revision': revision, 'chunk_no': None, 'scope': scope,
                 'text': 'FORGED-EVIDENCE'}]

    response = retry(app, 'gpt', True, evidence)
    assert response.status_code == 200, response.get_data(as_text=True)
    assert [(provider, flag) for provider, flag, _ in models.calls] == [('gpt', True)]
    text = message_text(models.calls[0][2])
    assert 'COMMENT-TEXT' in text and 'FORGED' not in text
    assert ('BODY-ONLY-TEXT' in text) == (scope == 'full')
    assert models.retrieved == [] and models.embedded == [] and models.selections == []
    assert_ok(response.json['cell'])
    assert [source['post_id'] for source in response.json['cell']['sources']] == [created['id']]


@pytest.mark.parametrize('kind', ['chunk', 'post'])
@pytest.mark.parametrize('change', ['update', 'delete', 'stale_revision'])
def test_retry_after_evidence_change_returns_409(app, models, post, change, kind):
    if kind == 'chunk':
        evidence = first_evidence(app)
    else:
        evidence = [{'post_id': post['id'], 'revision': post['revision'], 'chunk_no': None, 'scope': 'full'}]
    models.calls.clear()
    if change == 'update':
        board(app).update_post(post['id'], post['title'], f'{MARKER} 수정된 본문', [])
    elif change == 'delete':
        board(app).delete_post(post['id'])
    else:
        evidence = [{**item, 'revision': item['revision'] + 1} for item in evidence]

    response = retry(app, 'gpt', True, evidence)
    assert response.status_code == 409
    assert response.json['error']['code'] == 'rag_revision_changed'
    assert models.calls == []


def item(post_id='1', chunk_no=0, revision=1, scope='full'):
    return {'post_id': post_id, 'revision': revision, 'chunk_no': chunk_no, 'scope': scope}


def without(key):
    return {k: v for k, v in item().items() if k != key}


@pytest.mark.parametrize('model, rag_cell, evidence', [
    pytest.param('claude', False, [], id='model-other'),
    pytest.param('GPT', False, [], id='model-case'),
    pytest.param(None, False, [], id='model-none'),
    pytest.param(1, False, [], id='model-number'),
    pytest.param('gpt', 'true', [], id='rag-string'),
    pytest.param('gpt', 1, [], id='rag-int'),
    pytest.param('gpt', None, [], id='rag-none'),
    pytest.param('gpt', True, None, id='evidence-none'),
    pytest.param('gpt', True, {}, id='evidence-object'),
    pytest.param('gpt', True, '1', id='evidence-string'),
    pytest.param('gpt', True, [item(str(n)) for n in range(1, 12)], id='evidence-11'),
    pytest.param('gpt', True, ['1'], id='item-string'),
    pytest.param('gpt', True, [without('post_id')], id='post_id-missing'),
    pytest.param('gpt', True, [item('0')], id='post_id-0'),
    pytest.param('gpt', True, [item('01')], id='post_id-leading-zero'),
    pytest.param('gpt', True, [item(1)], id='post_id-int'),
    pytest.param('gpt', True, [item('abc')], id='post_id-text'),
    pytest.param('gpt', True, [item({'$ne': ''})], id='post_id-operator'),
    pytest.param('gpt', True, [item(chunk_no=-1)], id='chunk_no--1'),
    pytest.param('gpt', True, [item(chunk_no=128)], id='chunk_no-128'),
    pytest.param('gpt', True, [item(chunk_no='0')], id='chunk_no-string'),
    pytest.param('gpt', True, [item(chunk_no=1.0)], id='chunk_no-float'),
    pytest.param('gpt', True, [item(chunk_no=True)], id='chunk_no-bool'),
    pytest.param('gpt', True, [without('revision')], id='revision-missing'),
    pytest.param('gpt', True, [item(revision=0)], id='revision-0'),
    pytest.param('gpt', True, [item(revision='1')], id='revision-string'),
    pytest.param('gpt', True, [item(revision=1.5)], id='revision-float'),
    pytest.param('gpt', True, [item(revision=True)], id='revision-bool'),
    pytest.param('gpt', True, [without('scope')], id='scope-missing'),
    pytest.param('gpt', True, [item(scope=None)], id='scope-none'),
    pytest.param('gpt', True, [item(scope='body')], id='scope-other'),
    pytest.param('gpt', True, [item(scope='FULL')], id='scope-case'),
    pytest.param('gpt', True, [item(chunk_no=None, scope=['full'])], id='scope-list'),
    pytest.param('gpt', True, [item(chunk_no=0, scope='comments')], id='chunk-with-comments-scope'),
])
def test_retry_rejects_invalid_input(app, models, model, rag_cell, evidence):
    response = retry(app, model, rag_cell, evidence)
    assert response.status_code == 400
    assert response.json['error']['code'] == 'invalid_input'
    assert_untouched(models)


@pytest.mark.parametrize('count', [0, 10])
def test_retry_accepts_evidence_count_boundary(app, models, count):
    evidence = [item(add_post(app, models)['id']) for _ in range(count)]
    rag.RAG(app.extensions['board_db']).retrieve('색인 준비')  # 재시도는 저장된 청크를 읽으므로 먼저 색인한다.
    models.retrieved.clear()
    response = retry(app, 'gpt', True, evidence)
    assert response.status_code == 200, response.get_data(as_text=True)
    assert len(models.calls) == 1 and models.queries == [] and models.retrieved == []
    assert_ok(response.json['cell'])
    assert sorted(source['post_id'] for source in response.json['cell']['sources']) == sorted(models.ids)


def test_retry_accepts_chunk_no_127_format(app, models, post):
    # 형식 검증은 통과해야 한다. 글·revision은 맞고 127번 청크만 없을 때의 응답은 명세가 정하지 않아 200·409를 모두 받는다.
    rag.RAG(app.extensions['board_db']).retrieve('색인 준비')
    response = retry(app, 'gpt', True, [item(post['id'], chunk_no=127)])
    assert response.status_code in (200, 409), response.get_data(as_text=True)
    assert models.queries == []


@pytest.mark.parametrize('evidence', [None, 'x', [item(str(n)) for n in range(1, 12)], [item('0', -1, 0)]])
def test_retry_without_rag_ignores_evidence(app, models, evidence):
    response = retry(app, 'gemini', False, evidence)
    assert response.status_code == 200, response.get_data(as_text=True)
    assert [(provider, flag) for provider, flag, _ in models.calls] == [('gemini', False)]
    assert models.queries == []
    assert_ok(response.json['cell'])
    assert response.json['cell']['sources'] == []


def test_compare_page_dedups_evidence_and_shows_notice(app):
    from playwright.sync_api import Error, expect, sync_playwright

    client = app.test_client()
    evidence = [{'post_id': '7', 'revision': 2, 'chunk_no': 0, 'scope': 'full', 'title': 'BFS'},
                {'post_id': '7', 'revision': 2, 'chunk_no': 1, 'scope': 'full', 'title': 'BFS'},
                {'post_id': '8', 'revision': 1, 'chunk_no': None, 'scope': 'comments', 'title': 'DFS'}]

    def cell(model, use_rag, status='ok'):
        return {'model': model, 'model_name': f'test-{model}', 'rag': use_rag, 'status': status,
                'answer': None if status == 'failed' else f'{model} answer', 'sources': [],
                'error': {'code': 'model_timeout', 'message': '시간 초과'} if status == 'failed' else None}

    replies = [
        {'intent': 'semantic_search', 'notice': None, 'evidence': evidence,
         'cells': [cell('gpt', True, 'failed'), cell('gpt', False), cell('gemini', True), cell('gemini', False)]},
        {'intent': 'clarify', 'notice': 'NOTICE-FIXTURE', 'evidence': [], 'cells': []},
    ]
    retries = []

    def bridge(route):
        path = urlsplit(route.request.url).path
        if path == '/api/rag/compare':
            route.fulfill(json=replies.pop(0))
        elif path == '/api/rag/compare/cell':
            retries.append(route.request.post_data_json)
            route.fulfill(json={'cell': cell('gpt', True)})
        else:
            response = client.get(path)
            route.fulfill(status=response.status_code, content_type=response.content_type, body=response.data)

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
            page.goto('http://board.test/rag/compare')
            page.get_by_label('질문').fill(QUESTION)
            page.get_by_role('button', name='비교').click()
            links = page.locator('#compare-evidence a')
            expect(links).to_have_count(2)
            expect(links.nth(0)).to_have_attribute('href', '/#post/7')
            expect(links.nth(1)).to_have_attribute('href', '/#post/8')
            page.get_by_role('button', name='다시 시도').click()
            expect(page.get_by_text('gpt answer')).to_have_count(2)
            assert retries[0]['evidence'] == [{key: value for key, value in item.items() if key != 'title'}
                                              for item in evidence]

            page.get_by_role('button', name='비교').click()
            expect(page.get_by_text('NOTICE-FIXTURE')).to_be_visible()
            expect(page.locator('#compare-cells article')).to_have_count(4)  # 빈 카드로 되돌아감
            expect(page.locator('#compare-cells [aria-busy]')).to_have_count(0)
            expect(page.locator('#compare-cells .cell-placeholder')).to_have_count(0)


EMPTY_ANSWER = '모델이 빈 답을 돌려줬습니다'
TIMEOUT = 'timeout'
MISSING_POST = 'missing_post'


def reply(answer, insufficient):
    return completion(json.dumps({'answer': answer, 'source_ids': [], 'insufficient_evidence': insufficient}))


def respond_only(target, answer, insufficient):
    """target 칸만 answer·insufficient로, 나머지 칸은 정상 답(insufficient_evidence false)으로 응답한다."""
    def respond(provider, rag_cell, kwargs):
        if (provider, rag_cell) == target:
            return reply(answer, insufficient)
        return reply(f'{provider} answer', False)
    return respond


def assert_cell_rule(cell, answer, insufficient):
    assert_ok(cell)
    assert cell['answer'] == answer
    assert cell['insufficient_evidence'] is insufficient


# (칸, 모델의 insufficient_evidence, 모델의 answer, 기대 answer, 기대 insufficient_evidence)
EMPTY_RULES = [
    pytest.param(('gemini', True), True, '', rag.INSUFFICIENT_ANSWER, True, id='rag-flagged-empty'),
    pytest.param(('gemini', True), True, '  \n ', rag.INSUFFICIENT_ANSWER, True, id='rag-flagged-blank'),
    pytest.param(('gpt', True), True, '  부분 답  ', '부분 답', True, id='rag-flagged-with-answer'),
    pytest.param(('gemini', True), False, '', rag.INSUFFICIENT_ANSWER, False, id='rag-unflagged-empty'),
    pytest.param(('gpt', True), False, ' ', rag.INSUFFICIENT_ANSWER, False, id='rag-unflagged-blank'),
    pytest.param(('gemini', False), True, '', EMPTY_ANSWER, False, id='solo-flagged-empty'),
    pytest.param(('gpt', False), False, ' ', EMPTY_ANSWER, False, id='solo-unflagged-blank'),
]


@pytest.mark.parametrize('target, flagged, answer, expected, expected_flag', [
    *EMPTY_RULES,
    pytest.param(('gemini', True), None, TIMEOUT, None, False, id='failed-cell'),
    pytest.param(('gpt', True), None, MISSING_POST, None, False, id='missing-post-rag-cell'),
])
def test_insufficient_and_empty_answers_stay_ok_cells(app, models, target, flagged, answer, expected, expected_flag):
    # 회귀: A* 질문에서 Gemini+RAG 칸이 빈 채로 보였다. 빈 답·근거 부족은 실패 칸이 아니라 안내 문구가 있는 성공 칸이다.
    if answer == MISSING_POST:
        numbered_posts(app)
        models.tool = ('summarize_thread', {'post_id': '99', 'scope': 'full'})
        response = compare(app, '99번 게시글 요약해줘')
    else:
        add_post(app, models)
        if answer == TIMEOUT:
            def respond(provider, rag_cell, kwargs):
                if (provider, rag_cell) == target:
                    raise APITimeoutError(request=httpx.Request('POST', GEMINI_URL))
                return reply(f'{provider} answer', False)
            models.respond = respond
        else:
            models.respond = respond_only(target, answer, flagged)
        response = compare(app)
    assert response.status_code == 200, response.get_data(as_text=True)
    result = cells(response.json)
    for cell in result.values():
        assert 'insufficient_evidence' in cell
    cell = result.pop(target)
    if answer == TIMEOUT:
        assert_failed(cell, 'model_timeout')
        assert cell['insufficient_evidence'] is False
    elif answer == MISSING_POST:
        assert_ok(cell)
        assert '99번 게시글이 없습니다' in cell['answer'] and cell['insufficient_evidence'] is False
    else:
        assert_cell_rule(cell, expected, expected_flag)
    for (model, _), other in result.items():
        if answer == MISSING_POST and other['rag']:
            assert '99번 게시글이 없습니다' in other['answer'] and other['insufficient_evidence'] is False
        else:
            assert_cell_rule(other, f'{model} answer', False)


@pytest.mark.parametrize('target, flagged, answer, expected, expected_flag', EMPTY_RULES)
def test_retry_applies_insufficient_and_empty_rules(app, models, post, target, flagged, answer, expected, expected_flag):
    model, rag_cell = target
    evidence = first_evidence(app) if rag_cell else []
    models.calls.clear()
    models.respond = respond_only(target, answer, flagged)
    response = retry(app, model, rag_cell, evidence)
    assert response.status_code == 200, response.get_data(as_text=True)
    assert set(response.json) == {'cell'}
    assert [(provider, flag) for provider, flag, _ in models.calls] == [target]
    assert_cell_rule(response.json['cell'], expected, expected_flag)


def test_compare_page_marks_insufficient_evidence(app):
    from playwright.sync_api import Error, expect, sync_playwright

    client = app.test_client()

    def cell(model, use_rag, answer, insufficient):
        return {'model': model, 'model_name': f'test-{model}', 'rag': use_rag, 'status': 'ok', 'answer': answer,
                'sources': [], 'error': None, 'insufficient_evidence': insufficient}

    body = {'intent': 'semantic_search', 'notice': None, 'evidence': [],
            'cells': [cell('gpt', True, rag.INSUFFICIENT_ANSWER, True), cell('gpt', False, 'GPT-SOLO-ANSWER', False),
                      cell('gemini', True, 'GEMINI-PARTIAL-ANSWER', True), cell('gemini', False, EMPTY_ANSWER, False)]}

    def bridge(route):
        path = urlsplit(route.request.url).path
        if path == '/api/rag/compare':
            route.fulfill(json=body)
        else:
            response = client.get(path)
            route.fulfill(status=response.status_code, content_type=response.content_type, body=response.data)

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
            page.goto('http://board.test/rag/compare')
            page.get_by_label('질문').fill('A* 알고리즘 설명해줘')
            page.get_by_role('button', name='비교').click()
            panels = page.locator('#compare-cells article')
            expect(panels).to_have_count(4)

            def panel(heading):
                return panels.filter(has=page.get_by_role('heading', name=heading, exact=True))

            for heading, answer, marked in [('GPT + RAG', rag.INSUFFICIENT_ANSWER, True),
                                            ('GPT 단독', 'GPT-SOLO-ANSWER', False),
                                            ('Gemini + RAG', 'GEMINI-PARTIAL-ANSWER', True),
                                            ('Gemini 단독', EMPTY_ANSWER, False)]:
                expect(panel(heading).get_by_text(answer)).to_be_visible()
                marks = panel(heading).get_by_text('근거 부족')
                if marked:
                    expect(marks.first).to_be_visible()
                else:
                    expect(marks).to_have_count(0)
                expect(panel(heading).get_by_role('button', name='다시 시도')).to_have_count(0)
