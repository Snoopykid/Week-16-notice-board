import os
from types import SimpleNamespace
import traceback
from unittest.mock import MagicMock, Mock

import httpx
from dotenv import dotenv_values
from openai import APITimeoutError
from pydantic import BaseModel
import pytest

import llm
from seed import seed_database
from test_board import app


class Answer(BaseModel):
    answer: str
    count: int


@pytest.fixture
def sdk(monkeypatch):
    client = MagicMock()
    client.__enter__.return_value = client
    factory = Mock(return_value=client)
    monkeypatch.setattr(llm, 'OpenAI', factory)
    monkeypatch.setattr(llm, 'dotenv_values', lambda *args: {})
    monkeypatch.setenv('OPENAI_API_KEY', 'test-secret')
    monkeypatch.setenv('OPENAI_CHAT_MODEL', 'test-chat')
    monkeypatch.delenv('OPENAI_EMBEDDING_MODEL', raising=False)
    return factory, client


def response(text='{"answer":"안녕","count":1}', *, status='completed', kind='output_text'):
    return SimpleNamespace(status=status, output_text=text, output=[
        SimpleNamespace(type='message', content=[SimpleNamespace(type=kind)])
    ])


def test_model_failure_is_structured(sdk):
    factory, client = sdk
    client.responses.create.side_effect = APITimeoutError(
        request=httpx.Request('POST', 'https://example.test/test-secret'))
    with pytest.raises(llm.ModelError) as captured:
        llm.generate_json('응답', {})

    error = captured.value
    assert (error.code, error.status) == ('model_timeout', 503)
    assert error.message == str(error)
    assert 'test-secret' not in ''.join(traceback.format_exception(error))
    assert error.__context__ is None
    factory.assert_called_once_with(api_key='test-secret', timeout=20.0, max_retries=1,
                                    base_url='https://api.openai.com/v1')


def test_sdk_retry_and_error_redaction(monkeypatch, caplog):
    attempts = []

    def respond(request):
        attempts.append(request.url.path)
        return httpx.Response(500, headers={'retry-after': '0.001'},
                              json={'error': {'message': '공급자 원문과 test-secret'}})

    real_openai = llm.OpenAI
    http_client = httpx.Client(transport=httpx.MockTransport(respond))
    monkeypatch.setattr(llm, 'OpenAI', lambda **kwargs: real_openai(
        **kwargs, http_client=http_client))
    monkeypatch.setattr(llm, 'dotenv_values', lambda *args: {})
    monkeypatch.setenv('OPENAI_API_KEY', 'test-secret')

    with pytest.raises(llm.ModelError) as captured:
        llm.embed(['입력'])

    assert attempts == ['/v1/embeddings'] * 2
    assert http_client.is_closed
    assert captured.value.code == 'model_unavailable'
    assert captured.value.__context__ is None
    assert 'test-secret' not in caplog.text


def test_empty_embeddings_are_local(sdk):
    assert llm.embed([]) == []
    with pytest.raises(llm.ModelError) as captured:
        llm.embed([' '])
    assert captured.value.status == 400
    sdk[0].assert_not_called()


def test_missing_settings_are_local(sdk, monkeypatch):
    monkeypatch.delenv('OPENAI_CHAT_MODEL')
    with pytest.raises(llm.ModelError, match='OPENAI_CHAT_MODEL'):
        llm.generate_json('응답', {})
    monkeypatch.delenv('OPENAI_API_KEY')
    with pytest.raises(llm.ModelError, match='OPENAI_API_KEY'):
        llm.embed(['안녕'])
    sdk[0].assert_not_called()


def test_embedding_order_and_settings(sdk):
    client = sdk[1]
    first, second = [1.0] * 1536, [2.0] * 1536
    client.embeddings.create.return_value.data = [
        SimpleNamespace(index=1, embedding=second), SimpleNamespace(index=0, embedding=first)]
    assert llm.embed(['첫째', '둘째']) == [first, second]
    client.embeddings.create.assert_called_once_with(
        model='text-embedding-3-small', input=['첫째', '둘째'], dimensions=1536,
        encoding_format='float')


@pytest.mark.parametrize('vector', [
    [1.0], [0.0] * 1536, [float('nan')] * 1536, [float('inf')] * 1536,
    ['1'] * 1536, [True] * 1536, [10**400] * 1536,
])
def test_invalid_vectors_are_rejected(sdk, vector):
    sdk[1].embeddings.create.return_value.data = [SimpleNamespace(index=0, embedding=vector)]
    with pytest.raises(llm.ModelError) as captured:
        llm.embed(['입력'])
    assert captured.value.code == 'invalid_embedding'


@pytest.mark.parametrize('indices', [[], [0], [0, 0], [0, 2], [False, 1]])
def test_invalid_embedding_indices_are_rejected(sdk, indices):
    sdk[1].embeddings.create.return_value.data = [
        SimpleNamespace(index=index, embedding=[1.0] * 1536) for index in indices]
    with pytest.raises(llm.ModelError) as captured:
        llm.embed(['첫째', '둘째'])
    assert captured.value.code == 'invalid_embedding'


def test_json_object_with_or_without_response_model(sdk):
    client = sdk[1]
    client.responses.create.return_value = response()
    expected = {'answer': '안녕', 'count': 1}
    assert llm.generate_json('응답', {'질문': '👋'}) == expected
    assert llm.generate_json('응답', {'질문': '👋'}, response_model=Answer) == expected
    kwargs = client.responses.create.call_args.kwargs
    assert kwargs['model'] == 'test-chat'
    assert kwargs['text'] == {'format': {'type': 'json_object'}}
    assert 'JSON' in kwargs['instructions']
    assert kwargs['input'] == '다음 JSON 데이터를 처리하세요.\n{"질문": "👋"}'


@pytest.mark.parametrize('text, status, kind, code', [
    ('', 'completed', 'output_text', 'invalid_json'),
    ('test-secret', 'completed', 'output_text', 'invalid_json'),
    ('[]', 'completed', 'output_text', 'invalid_json'),
    ('{"count": NaN}', 'completed', 'output_text', 'invalid_json'),
    ('{"count": 1e999}', 'completed', 'output_text', 'invalid_json'),
    ('{}', 'incomplete', 'output_text', 'model_incomplete'),
    ('{}', 'failed', 'output_text', 'model_incomplete'),
    ('{}', 'completed', 'refusal', 'model_refusal'),
])
def test_invalid_json_responses_are_safe(sdk, text, status, kind, code):
    sdk[1].responses.create.return_value = response(text, status=status, kind=kind)
    with pytest.raises(llm.ModelError) as captured:
        llm.generate_json('응답', {})
    assert captured.value.code == code
    assert 'test-secret' not in ''.join(traceback.format_exception(captured.value))


@pytest.mark.parametrize('text', ['{"answer":"안녕"}', '{"answer":"안녕","count":"1"}',
                                  '{"answer":"안녕","count":true}'])
def test_response_model_requires_keys_and_strict_types(sdk, text):
    sdk[1].responses.create.return_value = response(text)
    with pytest.raises(llm.ModelError) as captured:
        llm.generate_json('응답', {}, response_model=Answer)
    assert captured.value.code == 'invalid_schema'
    assert captured.value.__context__ is None


@pytest.fixture
def provider():
    if os.getenv('BOARD_TEST_OPENAI') != '1':
        pytest.skip('실제 호출은 BOARD_TEST_OPENAI=1로 명시 실행')
    settings = llm._settings()
    if 'OPENAI_API_KEY' not in settings:
        pytest.skip('OPENAI_API_KEY 미설정')
    return settings


def test_provider_embedding(provider):
    vectors = llm.embed(['게시판 테스트', '검색 문서 테스트'])
    assert len(vectors) == 2
    assert all(len(vector) == 1536 and any(vector) for vector in vectors)
    assert all(-float('inf') < value < float('inf') for vector in vectors for value in vector)


def test_provider_generation(provider):
    if 'OPENAI_CHAT_MODEL' not in provider:
        pytest.skip('OPENAI_CHAT_MODEL 미설정')
    result = llm.generate_json('입력의 answer와 count를 그대로 가진 JSON 객체를 반환하세요.',
                               {'answer': '확인', 'count': 1}, response_model=Answer)
    assert result == {'answer': '확인', 'count': 1}


def test_live_rag_seed_questions(provider, app):
    if 'OPENAI_CHAT_MODEL' not in provider:
        pytest.skip('OPENAI_CHAT_MODEL 미설정')
    db = app.extensions['board_db']
    seed_database(db)
    client = app.test_client()

    q1 = client.post('/api/rag/ask', json={'question': 'BFS에서 방문 체크를 큐에 넣을 때 하는 이유는?'})
    assert q1.status_code == 200, q1.json
    assert q1.json['insufficient_evidence'] is False
    assert any(phrase in q1.json['answer'] for phrase in ('중복', '여러 번', '두 번'))
    assert '7' in {source['post_id'] for source in q1.json['sources']}

    q2 = client.post('/api/rag/ask', json={'question': '우리 실습에서 스레드 문맥 교환 평균이 몇 μs였어?'})
    assert q2.status_code == 200, q2.json
    assert q2.json['insufficient_evidence'] is True
    assert not any(character.isdecimal() for character in q2.json['answer'])
    assert db.posts.count_documents({'embedding': {'$exists': True}}) == 32


def test_provider_gemini_chat_json_object():
    if os.getenv('BOARD_TEST_OPENAI') != '1':
        pytest.skip('실제 호출은 BOARD_TEST_OPENAI=1로 명시 실행')
    file_values = dotenv_values(llm.ENV_FILE)
    key, model = ((os.getenv(name, file_values.get(name)) or '').strip()
                  for name in ('GEMINI_API_KEY', 'GEMINI_CHAT_MODEL'))
    if not key:
        pytest.skip('GEMINI_API_KEY 미설정')
    if not model:
        pytest.skip('GEMINI_CHAT_MODEL 미설정')
    result = llm.generate_chat_json('gemini', '입력의 answer와 count를 그대로 가진 JSON 객체를 반환하세요.',
                                    {'answer': '확인', 'count': 1}, response_model=Answer)
    assert result == {'answer': '확인', 'count': 1}
