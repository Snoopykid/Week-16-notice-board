"""OpenAI Responses and embeddings for the board's RAG workflow."""

from functools import lru_cache
import json
import math
import os
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from llm import LLMError
from rag_chunking import d_documents


def embedding_config():
    model = os.getenv("OPENAI_EMBEDDING_MODEL", "text-embedding-3-small")
    return model, int(os.getenv("OPENAI_EMBEDDING_DIMENSIONS", "768"))


def chunk_config():
    limit = int(os.getenv("RAG_CHUNK_SIZE", "1000"))
    overlap = int(os.getenv("RAG_CHUNK_OVERLAP", "130"))
    if not 0 <= overlap < limit <= 8192:
        raise ValueError("청크 크기와 겹침 설정을 확인해 주세요.")
    return limit, overlap


def index_config():
    return ":".join(map(str, (*embedding_config(), *chunk_config(), "openai-d-v1")))


def request_api(endpoint, payload):
    key = os.getenv("OPENAI_API_KEY", "").strip()
    if not key:
        raise LLMError("프로젝트 .env에 OPENAI_API_KEY를 설정해 주세요.")
    req = Request(f"https://api.openai.com/v1/{endpoint}",
                  data=json.dumps(payload).encode("utf-8"),
                  headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    try:
        with urlopen(req, timeout=45) as response:
            return json.load(response)
    except HTTPError as error:
        retry_after = error.headers.get("Retry-After", "")
        try:
            code = json.load(error)["error"].get("code")
        except (AttributeError, KeyError, TypeError, ValueError, OSError):
            code = None
        hint = " · 사용 한도 또는 결제 상태를 확인해 주세요" if code == "insufficient_quota" else ""
        raise LLMError(f"OpenAI API 요청 실패 (HTTP {error.code}){hint}", error.code,
                       ("insufficient_quota",) if code == "insufficient_quota" else (),
                       int(retry_after) if retry_after.isdigit() else None) from None
    except (URLError, OSError, ValueError):
        raise LLMError("OpenAI API 응답을 받지 못했습니다.") from None


def generate_json(instructions, data, schema):
    response = request_api("responses", {
        "model": os.getenv("OPENAI_LLM_MODEL", "gpt-5.6-luna"),
        "instructions": instructions,
        "input": json.dumps(data, ensure_ascii=False),
        "store": False,
        "reasoning": {"effort": os.getenv("OPENAI_REASONING_EFFORT", "low")},
        "max_output_tokens": int(os.getenv("OPENAI_MAX_OUTPUT_TOKENS", "1200")),
        "text": {"format": {"type": "json_schema", "name": "board_rag_output", "strict": True,
                            "schema": {**schema, "additionalProperties": False}}},
    })
    try:
        text = "".join(part["text"] for item in response["output"] if item["type"] == "message"
                       for part in item["content"] if part["type"] == "output_text")
        result = json.loads(text)
        if response.get("status") != "completed" or not isinstance(result, dict):
            raise ValueError
        return result
    except (AttributeError, KeyError, TypeError, ValueError):
        raise LLMError("OpenAI의 구조화 응답이 비어 있거나 완료되지 않았습니다.") from None


def embed_documents(documents):
    model, dimensions = embedding_config()
    response = request_api("embeddings", {"model": model, "input": documents,
                                           "dimensions": dimensions, "encoding_format": "float"})
    try:
        rows = sorted(response["data"], key=lambda row: row["index"])
        vectors = [row["embedding"] for row in rows]
        if [row["index"] for row in rows] == list(range(len(documents))) and all(
            len(vector) == dimensions and any(vector)
            and all(type(value) in (float, int) and math.isfinite(value) for value in vector)
            for vector in vectors
        ):
            return vectors
    except (KeyError, TypeError, OverflowError):
        pass
    raise LLMError("OpenAI API가 올바른 임베딩을 반환하지 않았습니다.")


@lru_cache(maxsize=4)
def encoding(model):
    import tiktoken
    return tiktoken.encoding_for_model(model)


def count_tokens(value):
    model, _ = embedding_config()
    return len(encoding(model).encode_ordinary(value))


def openai_documents(title, body, tags, comments):
    limit, overlap = chunk_config()
    return d_documents(title, body, tags, comments, count_tokens, limit, overlap)
