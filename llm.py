"""채팅 모델 연결. 모델 이름은 .env의 CHAT_MODEL에서 읽는다.

    python llm.py   # 단순 호출과 tool calling 확인
"""
import json
import os
import re
import sys
from pathlib import Path

from dotenv import dotenv_values, load_dotenv
from langchain_anthropic import ChatAnthropic
from langchain_google_genai import ChatGoogleGenerativeAI

load_dotenv()


def get_chat_model():
    name = os.getenv("CHAT_MODEL")
    if not name:
        raise RuntimeError(".env에 CHAT_MODEL을 넣어 주세요.")
    if name.startswith("claude"):
        # 생각(thinking) 토큰도 max_tokens에 포함되므로 넉넉히 둔다.
        return ChatAnthropic(model=name, max_tokens=16000, timeout=60, max_retries=2,
                             **anthropic_connection())
    if name.startswith("gemini"):
        require_key("GOOGLE_API_KEY")
        return ChatGoogleGenerativeAI(model=name, timeout=60, max_retries=2)
    raise RuntimeError(f"아직 연결하지 않은 모델입니다: {name}")


def anthropic_connection():
    """Claude 키와 주소는 .env를 우선한다.

    셸에 ANTHROPIC_BASE_URL이 이미 있으면 load_dotenv()가 덮어쓰지 않아, 키가 다른 서버로 간다.
    """
    saved = dotenv_values(Path(__file__).with_name(".env"))
    key = saved.get("ANTHROPIC_API_KEY") or os.getenv("ANTHROPIC_API_KEY")
    if not key:
        raise RuntimeError(".env에 ANTHROPIC_API_KEY를 넣어 주세요.")
    url = saved.get("ANTHROPIC_BASE_URL") or os.getenv("ANTHROPIC_BASE_URL")
    return {"api_key": key, **({"base_url": url} if url else {})}


def parse_json_object(text):
    """모델이 쓴 글에서 JSON 객체 하나를 꺼낸다. 앞뒤 말이 붙어도 읽고, 없거나 깨졌으면 None."""
    match = re.search(r"\{.*\}", text, re.DOTALL)
    try:
        data = json.loads(match.group(0)) if match else None
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def require_key(variable):
    if not os.getenv(variable):
        raise RuntimeError(f".env에 {variable}를 넣어 주세요.")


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
