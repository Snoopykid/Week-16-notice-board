"""OpenAI 호출과 검색·생성 응답 검증."""

import json
import math
import os
from contextvars import ContextVar
from pathlib import Path
from time import monotonic

from dotenv import dotenv_values
from openai import APIConnectionError, APIStatusError, APITimeoutError, OpenAI, OpenAIError
from pydantic import BaseModel, ValidationError


EMBEDDING_MODEL = 'text-embedding-3-small'
EMBEDDING_DIMENSIONS = 1536
TIMEOUT = 20.0
MAX_RETRIES = 1
ENV_FILE = Path(__file__).with_name('.env')
OPENAI_URL = 'https://api.openai.com/v1'
CHAT_PROVIDERS = {
    'gpt': (OPENAI_URL, 'OPENAI_API_KEY', 'OPENAI_CHAT_MODEL'),
    'gemini': ('https://generativelanguage.googleapis.com/v1beta/openai/', 'GEMINI_API_KEY', 'GEMINI_CHAT_MODEL'),
}
request_deadline = ContextVar('request_deadline', default=None)


class ModelError(Exception):
    def __init__(self, code: str, message: str, status: int = 503):
        self.code, self.message, self.status = code, message, status
        super().__init__(message)


def _settings() -> dict[str, str]:
    file_values = dotenv_values(ENV_FILE)
    settings = {}
    for name in ('OPENAI_API_KEY', 'OPENAI_CHAT_MODEL', 'OPENAI_EMBEDDING_MODEL',
                 'GEMINI_API_KEY', 'GEMINI_CHAT_MODEL'):
        value = (os.getenv(name, file_values.get(name)) or '').strip()
        if value and value != 'replace-me':
            settings[name] = value
    return settings


def _required(settings: dict[str, str], name: str) -> str:
    if name not in settings:
        raise ModelError('model_not_configured', f'{name} 설정이 필요합니다.')
    return settings[name]


def _request(settings: dict[str, str], call, *, base_url, key_name):
    key = _required(settings, key_name)
    deadline = request_deadline.get()
    timeout = TIMEOUT if deadline is None else min(TIMEOUT, deadline - monotonic())
    if timeout <= 0:
        raise ModelError('model_timeout', '모델 응답 시간이 초과되었습니다.')
    try:
        with OpenAI(api_key=key, timeout=timeout, max_retries=MAX_RETRIES if deadline is None else 0,
                    base_url=base_url) as client:
            return call(client)
    except APITimeoutError:
        error = ModelError('model_timeout', '모델 응답 시간이 초과되었습니다.')
    except (APIConnectionError, APIStatusError) as failure:
        transient = deadline is not None and (isinstance(failure, APIConnectionError)
                                             or failure.status_code in (408, 429)
                                             or failure.status_code >= 500)
        error = ModelError('model_transient' if transient else 'model_unavailable', '모델 호출에 실패했습니다.')
    except (OpenAIError, ValidationError, ValueError, TypeError):
        error = ModelError('model_unavailable', '모델 호출에 실패했습니다.')
    # 공급자 예외에는 요청과 응답 원문이 연결되어 있을 수 있다.
    raise error


def embedding_model() -> str:
    return _settings().get('OPENAI_EMBEDDING_MODEL', EMBEDDING_MODEL)


def valid_vector(vector) -> bool:
    try:
        return (isinstance(vector, list) and len(vector) == EMBEDDING_DIMENSIONS
                and all(type(value) in (int, float) and math.isfinite(value) for value in vector)
                and any(vector))
    except OverflowError:
        return False


def embed(texts: list[str], *, model: str | None = None) -> list[list[float]]:
    if not texts:
        return []
    if any(not isinstance(text, str) or not text.strip() for text in texts):
        raise ModelError('invalid_input', '임베딩 입력은 비어 있지 않은 문자열이어야 합니다.', 400)
    settings = _settings()
    result = _request(settings, lambda client: client.embeddings.create(
        model=model or settings.get('OPENAI_EMBEDDING_MODEL', EMBEDDING_MODEL), input=texts,
        dimensions=EMBEDDING_DIMENSIONS, encoding_format='float'),
        base_url=OPENAI_URL, key_name='OPENAI_API_KEY')

    try:
        vectors = {}
        for item in result.data:
            index, vector = item.index, item.embedding
            if (type(index) is not int or not 0 <= index < len(texts) or index in vectors
                    or not valid_vector(vector)):
                break
            vectors[index] = vector
        else:
            if len(vectors) == len(texts):
                return [vectors[index] for index in range(len(texts))]
    except (AttributeError, OverflowError, TypeError):
        pass
    raise ModelError('invalid_embedding', '모델의 임베딩 응답이 올바르지 않습니다.')


def _finite_float(text: str) -> float:
    value = float(text)
    if not math.isfinite(value):
        raise ValueError
    return value


def _json_payload(data):
    try:
        payload = json.dumps(data, ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError):
        payload = None
    if payload is None:
        raise ModelError('invalid_input', '모델 입력은 JSON으로 표현할 수 있어야 합니다.', 400)
    return payload


def generate_json(instructions: str, data: dict, *,
                  response_model: type[BaseModel] | None = None) -> dict:
    payload = _json_payload(data)
    settings = _settings()
    model = _required(settings, 'OPENAI_CHAT_MODEL')
    result = _request(settings, lambda client: client.responses.create(
        model=model, instructions=instructions + '\n응답은 JSON 객체로 반환하세요.',
        input=f'다음 JSON 데이터를 처리하세요.\n{payload}',
        text={'format': {'type': 'json_object'}}, store=False),
        base_url=OPENAI_URL, key_name='OPENAI_API_KEY')

    if getattr(result, 'status', None) != 'completed':
        raise ModelError('model_incomplete', '모델 응답이 완료되지 않았습니다.')
    try:
        refused = any(part.type == 'refusal' for item in result.output if item.type == 'message'
                      for part in item.content)
        output = result.output_text
    except (AttributeError, TypeError):
        refused, output = False, None
    if refused:
        raise ModelError('model_refusal', '모델이 응답 생성을 거부했습니다.')
    return _parse_json(output, response_model)


def chat_model_name(provider):
    return _settings().get(CHAT_PROVIDERS[provider][2])


def generate_chat_json(provider, instructions, data, *, response_model=None):
    base_url, key_name, model_name = CHAT_PROVIDERS[provider]
    settings = _settings()
    model = _required(settings, model_name)
    payload = _json_payload(data)
    result = _request(settings, lambda client: client.chat.completions.create(
        model=model, response_format={'type': 'json_object'}, messages=[
            {'role': 'system', 'content': instructions + '\n응답은 JSON 객체로 반환하세요.'},
            {'role': 'user', 'content': f'다음 JSON 데이터를 처리하세요.\n{payload}'},
        ]), base_url=base_url, key_name=key_name)
    if not result.choices:
        raise ModelError('model_incomplete', '모델 응답이 완료되지 않았습니다.')
    choice = result.choices[0]
    if choice.message.refusal:
        raise ModelError('model_refusal', '모델이 응답 생성을 거부했습니다.')
    if choice.finish_reason != 'stop':
        raise ModelError('model_incomplete', '모델 응답이 완료되지 않았습니다.')
    return _parse_json(choice.message.content, response_model)


def _parse_json(output, response_model):
    try:
        value = json.loads(output, parse_float=_finite_float, parse_constant=_finite_float)
    except (TypeError, ValueError, RecursionError):
        value = None
    if not isinstance(value, dict):
        raise ModelError('invalid_json', '모델이 올바른 JSON 객체를 반환하지 않았습니다.')
    if response_model is not None:
        try:
            response_model.model_validate_json(output, strict=True)
        except ValidationError:
            valid = False
        else:
            valid = True
        if not valid:
            raise ModelError('invalid_schema', '모델 응답이 지정한 구조와 일치하지 않습니다.')
    return value
