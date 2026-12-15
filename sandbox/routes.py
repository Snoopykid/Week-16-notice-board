"""개발자 모드(샌드박스) API. 서비스 데이터는 바꾸지 않고, 실험 결과는 sandbox/results에 저장한다."""
from flask import Blueprint, request

from backend.validation import invalid
from sandbox import evaluation, experiments


sandbox_api = Blueprint("sandbox", __name__, url_prefix="/api/sandbox")


def requested_split():
    body = request.get_json(silent=True)
    split = body.get("split") if isinstance(body, dict) else None
    if split not in evaluation.SPLITS:
        raise invalid(split="tune, eval, all 중 하나를 지정해 주세요.")
    return split


@sandbox_api.get("/dataset")
def dataset():
    return experiments.dataset_summary()


@sandbox_api.post("/retrieval")
def retrieval():
    return experiments.run_retrieval(requested_split())


@sandbox_api.post("/generation")
def generation():
    return experiments.run_generation(requested_split())


@sandbox_api.post("/chat")
def chat():
    body = request.get_json(silent=True)
    body = body if isinstance(body, dict) else {}
    message, mode = body.get("message"), body.get("mode")
    if not isinstance(message, str) or not message.strip() or len(message) > 2000:
        raise invalid(message="질문을 1~2000자로 입력해 주세요.")
    if mode not in (experiments.NO_RAG, *evaluation.CHUNK_CONFIGS):
        raise invalid(mode="RAG 미사용 또는 청킹 설정 중 하나를 골라 주세요.")
    return experiments.chat(message.strip(), mode)
