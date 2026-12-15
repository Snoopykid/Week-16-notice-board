"""Server-side Gemini API client."""

import json
import math
import os
import re
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

EMBEDDING_MODEL = "gemini-embedding-2"
EMBEDDING_DIMENSIONS = 768


class LLMError(RuntimeError):
    def __init__(self, message, status=None, quota_ids=(), retry_after=None):
        super().__init__(message)
        self.status = status
        self.quota_ids = quota_ids
        self.retry_after = retry_after


def rate_limit_details(error):
    if error.code != 429:
        return (), None
    try:
        details = json.load(error)["error"].get("details", [])
        quotas = tuple(item["quotaId"] for detail in details
                       for item in detail.get("violations", []) if isinstance(item.get("quotaId"), str))
        seconds = next((detail["retryDelay"] for detail in details if "retryDelay" in detail), "")
        delay = math.ceil(float(seconds[:-1])) if re.fullmatch(r"\d+(?:\.\d+)?s", seconds) else None
        return quotas, delay
    except (AttributeError, KeyError, TypeError, ValueError, OSError):
        return (), None


def call(model, method, payload):
    key = os.environ.get("LLM-API-KEY", "").strip() or os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        raise LLMError("프로젝트 .env에 LLM-API-KEY를 설정해 주세요.")
    if not re.fullmatch(r"[a-z0-9][a-z0-9.-]*", model):
        raise LLMError("Gemini 모델 이름이 올바르지 않습니다.")
    request = Request(
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:{method}",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "x-goog-api-key": key},
    )
    try:
        with urlopen(request, timeout=30) as response:
            return json.load(response)
    except HTTPError as error:
        quotas, delay = rate_limit_details(error)
        raise LLMError(f"Gemini API 요청 실패 (HTTP {error.code})", error.code, quotas, delay) from None
    except (URLError, TimeoutError, OSError):
        raise LLMError("Gemini API에 연결할 수 없습니다.") from None
    except ValueError:
        raise LLMError("Gemini API 응답을 읽을 수 없습니다.") from None


def generate(prompt):
    model = os.environ.get("GEMINI_GENERATION_MODEL", "gemini-3.5-flash-lite")
    result = call(model, "generateContent", {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"maxOutputTokens": 256},
    })
    try:
        parts = result["candidates"][0]["content"]["parts"]
        answer = "".join(part.get("text", "") for part in parts if not part.get("thought"))
    except (AttributeError, KeyError, IndexError, TypeError):
        answer = ""
    if not answer.strip():
        raise LLMError("Gemini API가 텍스트 답변을 반환하지 않았습니다.")
    return answer.strip()


def embed_documents(documents):
    result = call(EMBEDDING_MODEL, "batchEmbedContents", {
        "requests": [{
            "model": f"models/{EMBEDDING_MODEL}",
            "content": {"parts": [{"text": document}]},
            "outputDimensionality": EMBEDDING_DIMENSIONS,
        } for document in documents],
    })
    try:
        vectors = [item["values"] for item in result["embeddings"]]
        if len(vectors) == len(documents) and all(
            len(vector) == EMBEDDING_DIMENSIONS
            and all(type(value) in (int, float) and math.isfinite(value) for value in vector)
            and any(vector)
            for vector in vectors
        ):
            return vectors
    except (KeyError, TypeError, OverflowError):
        pass
    raise LLMError("Gemini API가 올바른 임베딩을 반환하지 않았습니다.")
