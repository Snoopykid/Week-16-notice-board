"""채팅 모델 연결. 모델 이름은 .env의 CHAT_MODEL에서 읽는다.

    python llm.py   # 단순 호출과 tool calling 확인
"""
import os
import sys

from dotenv import load_dotenv
from langchain_google_genai import ChatGoogleGenerativeAI

load_dotenv()


def get_chat_model():
    name = os.getenv("CHAT_MODEL")
    if not name:
        raise RuntimeError(".env에 CHAT_MODEL을 넣어 주세요.")
    if not name.startswith("gemini"):
        raise RuntimeError(f"아직 연결하지 않은 모델입니다: {name}")
    if not os.getenv("GOOGLE_API_KEY"):
        raise RuntimeError(".env에 GOOGLE_API_KEY를 넣어 주세요.")
    return ChatGoogleGenerativeAI(model=name, timeout=60, max_retries=2)


def add(a: int, b: int) -> int:
    """두 정수를 더한다."""
    return a + b


def main():
    try:
        model = get_chat_model()
    except RuntimeError as e:
        sys.exit(str(e))

    print("[단순 호출]", model.invoke("한 문장으로 자기소개해 줘.").text)
    calls = model.bind_tools([add]).invoke("add 도구로 17과 25를 더해 줘.").tool_calls
    print("[tool calling]", [(c["name"], c["args"]) for c in calls] or "tool을 호출하지 않음")


if __name__ == "__main__":
    main()
