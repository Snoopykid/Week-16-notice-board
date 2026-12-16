"""Local stdio MCP server for the learning board."""

import asyncio
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from time import perf_counter
from uuid import uuid4

import psycopg
from mcp import types
from mcp.server import Server
from mcp.server.stdio import stdio_server
from pydantic import ValidationError

from llm import LLMError
from mcp_tools import PostInput, SearchInput, TagInput, ToolError, get_post, search_posts, suggest_tags

LOG_PATH = Path(os.getenv("MCP_LOG_PATH", str(Path(__file__).with_name("ignore") / "mcp-calls.jsonl")))
TOOLS = {
    "search_posts": (SearchInput, search_posts, "키워드 또는 의미 검색. 태그와 한국 날짜 범위로 제한할 수 있습니다."),
    "get_post": (PostInput, get_post, "게시글 ID로 본문·댓글·출처를 조회합니다."),
    "suggest_tags": (TagInput, suggest_tags, "초안의 기존 태그와 새 태그를 추천합니다."),
}
server = Server("notice-board")


@server.list_tools()
async def list_tools():
    return [
        types.Tool(name=name, description=description, inputSchema=model.model_json_schema(),
                   annotations=types.ToolAnnotations(readOnlyHint=True))
        for name, (model, _, description) in TOOLS.items()
    ]


def dispatch(name, arguments):
    call_id = uuid4().hex
    started = perf_counter()
    result_count = 0
    error = None
    data = None
    try:
        if name not in TOOLS:
            raise ToolError("UNKNOWN_TOOL", "등록되지 않은 도구입니다.")
        model, operation, _ = TOOLS[name]
        data, result_count = operation(model.model_validate(arguments))
    except ValidationError as exc:
        first = exc.errors(include_input=False, include_context=False, include_url=False)[0]
        field = first["loc"][0] if first["loc"] else None
        detail = first["msg"] if first["type"] == "value_error" else "입력 형식과 허용 범위를 확인해 주세요."
        if field in model.model_fields:
            detail = f"{field}: {detail}"
        error = {"code": "INVALID_INPUT", "message": detail}
    except ToolError as exc:
        error = {"code": exc.code, "message": str(exc)}
    except LLMError:
        error = {"code": "UPSTREAM_ERROR", "message": "OpenAI 요청을 처리하지 못했습니다."}
    except psycopg.Error:
        error = {"code": "DATABASE_ERROR", "message": "게시판 데이터베이스 요청을 처리하지 못했습니다."}
    except Exception:
        error = {"code": "INTERNAL_ERROR", "message": "도구 실행 중 오류가 발생했습니다."}

    log = {"timestamp": datetime.now(timezone.utc).isoformat(), "call_id": call_id,
           "tool": name if name in TOOLS else "unknown", "status": "error" if error else "ok",
           "duration_ms": round((perf_counter()-started)*1000), "result_count": result_count,
           "error_code": error["code"] if error else None}
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with LOG_PATH.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(log, ensure_ascii=False) + "\n")

    payload = {"ok": error is None, "call_id": call_id, **({"error": error} if error else {"data": data})}
    text = json.dumps(payload, ensure_ascii=False, default=lambda value: value.isoformat())
    return types.CallToolResult(
        content=[types.TextContent(type="text", text=text)],
        structuredContent=json.loads(text),
        isError=error is not None,
    )


@server.call_tool(validate_input=False)
async def call_tool(name, arguments):
    return await asyncio.to_thread(dispatch, name, arguments)


async def main():
    async with stdio_server() as (read, write):
        await server.run(read, write, server.create_initialization_options())


if __name__ == "__main__":
    asyncio.run(main())
