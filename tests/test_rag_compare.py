import json
import threading
from types import SimpleNamespace
from unittest.mock import MagicMock

import httpx
from openai import APITimeoutError
from pydantic import BaseModel
import pytest

import llm
import rag
from board_db import BoardDB
from llm import ModelError
from test_board import app


OPENAI_URL = 'https://api.openai.com/v1'
GEMINI_URL = 'https://generativelanguage.googleapis.com/v1beta/openai/'
MARKER = 'QUEUE-EVIDENCE-MARKER'
QUESTION = 'BFS에서 큐에 넣을 때 방문 체크를 하는 이유는?'
CELLS = {('gpt', True), ('gpt', False), ('gemini', True), ('gemini', False)}
SETTINGS = {'OPENAI_API_KEY': 'gpt-secret', 'OPENAI_CHAT_MODEL': 'test-gpt',
            'GEMINI_API_KEY': 'gemini-secret', 'GEMINI_CHAT_MODEL': 'test-gemini'}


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
    def embed(texts, **kwargs):
        providers.queries.extend(text for text in texts if text == QUESTION)
        return [vector() for _ in texts]

    monkeypatch.setattr(rag, 'embed', embed)
    return providers


def add_post(app, models, body=f'{MARKER} 큐에 넣을 때 방문 표시를 해야 중복 삽입을 막는다.'):
    created = BoardDB(app.extensions['board_db']).create_post('BFS 방문 체크', body, [])
    models.ids.append(created['id'])
    return created


@pytest.fixture
def post(app, models):
    return add_post(app, models)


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
    board = client.get('/').get_data(as_text=True)
    assert '/rag/compare' in board and 'RAG 비교' in board


def test_four_cells_share_one_search(app, models, post):
    response = compare(app)
    assert response.status_code == 200, response.get_data(as_text=True)
    assert response.json['evidence'] == [{'post_id': post['id'], 'chunk_no': 0,
                                          'revision': post['revision'], 'title': post['title']}]
    assert models.queries == [QUESTION]
    assert sorted((provider, rag_cell) for provider, rag_cell, _ in models.calls) == sorted(CELLS)

    for (model, rag_cell), cell in cells(response.json).items():
        assert_ok(cell)
        assert cell['model_name'] == f'test-{model}'
        assert cell['answer'] == f'{model} answer'
        assert [source['post_id'] for source in cell['sources']] == ([post['id']] if rag_cell else [])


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
    before = {name: db[name].count_documents({}) for name in db.list_collection_names()}
    assert compare(app).status_code == 200
    after = {name: db[name].count_documents({}) for name in db.list_collection_names()}
    assert after == before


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


def test_search_failure_calls_no_model(app, models, post, monkeypatch):
    def fail(texts, **kwargs):
        raise ModelError('model_timeout', 'Timed out')

    monkeypatch.setattr(rag, 'embed', fail)
    response = compare(app)
    assert response.status_code == 503
    assert response.json['error']['code'] == 'model_timeout'
    assert models.calls == []


@pytest.mark.parametrize('missing, failed', [
    ('GEMINI_API_KEY', 'gemini'), ('GEMINI_CHAT_MODEL', 'gemini'),
    ('OPENAI_API_KEY', 'gpt'), ('OPENAI_CHAT_MODEL', 'gpt')])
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
    forged = [{**item, 'text': 'FORGED-EVIDENCE', 'title': 'FORGED-TITLE'} for item in evidence]

    response = retry(app, 'gemini', rag_cell, forged)
    assert response.status_code == 200, response.get_data(as_text=True)
    assert set(response.json) == {'cell'}
    assert models.queries == []
    assert [(provider, flag) for provider, flag, _ in models.calls] == [('gemini', rag_cell)]
    assert 'FORGED' not in message_text(models.calls[0][2])
    cell = response.json['cell']
    assert (cell['model'], cell['rag'], cell['model_name']) == ('gemini', rag_cell, 'test-gemini')
    assert_ok(cell)
    assert [source['post_id'] for source in cell['sources']] == ([post['id']] if rag_cell else [])


@pytest.mark.parametrize('change', ['update', 'delete', 'stale_revision'])
def test_retry_after_evidence_change_returns_409(app, models, post, change):
    evidence = first_evidence(app)
    models.calls.clear()
    board = BoardDB(app.extensions['board_db'])
    if change == 'update':
        board.update_post(post['id'], post['title'], f'{MARKER} 수정된 본문', [])
    elif change == 'delete':
        board.delete_post(post['id'])
    else:
        evidence = [{**item, 'revision': item['revision'] + 1} for item in evidence]

    response = retry(app, 'gpt', True, evidence)
    assert response.status_code == 409
    assert response.json['error']['code'] == 'rag_revision_changed'
    assert models.calls == []


def item(post_id='1', chunk_no=0, revision=1):
    return {'post_id': post_id, 'chunk_no': chunk_no, 'revision': revision}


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
    pytest.param('gpt', True, [item(str(n)) for n in range(1, 6)], id='evidence-5'),
    pytest.param('gpt', True, ['1'], id='item-string'),
    pytest.param('gpt', True, [without('post_id')], id='post_id-missing'),
    pytest.param('gpt', True, [item('0')], id='post_id-0'),
    pytest.param('gpt', True, [item('01')], id='post_id-leading-zero'),
    pytest.param('gpt', True, [item(1)], id='post_id-int'),
    pytest.param('gpt', True, [item('abc')], id='post_id-text'),
    pytest.param('gpt', True, [item({'$ne': ''})], id='post_id-operator'),
    pytest.param('gpt', True, [without('chunk_no')], id='chunk_no-missing'),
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
])
def test_retry_rejects_invalid_input(app, models, model, rag_cell, evidence):
    response = retry(app, model, rag_cell, evidence)
    assert response.status_code == 400
    assert response.json['error']['code'] == 'invalid_input'
    assert_untouched(models)


@pytest.mark.parametrize('count', [0, 4])
def test_retry_accepts_evidence_count_boundary(app, models, count):
    evidence = [item(add_post(app, models)['id']) for _ in range(count)]
    rag.RAG(app.extensions['board_db']).retrieve('색인 준비')  # 재시도는 저장된 청크를 읽으므로 먼저 색인한다.
    response = retry(app, 'gpt', True, evidence)
    assert response.status_code == 200, response.get_data(as_text=True)
    assert len(models.calls) == 1 and models.queries == []
    assert_ok(response.json['cell'])
    assert sorted(source['post_id'] for source in response.json['cell']['sources']) == sorted(models.ids)


def test_retry_accepts_chunk_no_127_format(app, models, post):
    # 형식 검증은 통과해야 한다. 글·revision은 맞고 127번 청크만 없을 때의 응답은 명세가 정하지 않아 200·409를 모두 받는다.
    rag.RAG(app.extensions['board_db']).retrieve('색인 준비')
    response = retry(app, 'gpt', True, [item(post['id'], chunk_no=127)])
    assert response.status_code in (200, 409), response.get_data(as_text=True)
    assert models.queries == []


@pytest.mark.parametrize('evidence', [None, 'x', [item(str(n)) for n in range(1, 6)], [item('0', -1, 0)]])
def test_retry_without_rag_ignores_evidence(app, models, evidence):
    response = retry(app, 'gemini', False, evidence)
    assert response.status_code == 200, response.get_data(as_text=True)
    assert [(provider, flag) for provider, flag, _ in models.calls] == [('gemini', False)]
    assert models.queries == []
    assert_ok(response.json['cell'])
    assert response.json['cell']['sources'] == []
