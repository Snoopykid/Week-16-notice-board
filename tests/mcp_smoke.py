"""Exercise the real local MCP process against the indexed board."""

import asyncio
import json
import os
from pathlib import Path
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parents[1]
LOG_PATH = ROOT / "ignore" / "mcp-calls.jsonl"
TITLE = "mini GPT 구현"
SYNTHETIC_BODY = "테스트용 초안입니다. 작은 GPT 언어 모델의 임베딩과 어텐션을 구현하는 과정을 설명합니다."


async def check_session(env, *, verify_failure=False):
    params = StdioServerParameters(
        command=sys.executable, args=["-X", "utf8", str(ROOT/"mcp_server.py")],
        cwd=str(ROOT), env={**env, "MCP_LOG_PATH": str(LOG_PATH)},
    )
    calls = {}
    async with stdio_client(params) as (read, write), ClientSession(read, write) as client:
        await client.initialize()
        tools = await client.list_tools()
        assert {tool.name for tool in tools.tools} == {"search_posts", "get_post", "suggest_tags"}
        assert all(tool.annotations.readOnlyHint for tool in tools.tools)

        async def check(name, params, error=None):
            result = await client.call_tool(name, params)
            payload = result.structuredContent
            assert payload and bool(result.isError) == bool(error), result
            assert payload["ok"] is not bool(error)
            assert all(block.text for block in result.content)
            if error:
                assert payload["error"]["code"] == error, payload
            calls[payload["call_id"]] = (name, error)
            return payload.get("data")

        if verify_failure:
            await check("suggest_tags", {"title": TITLE, "body": SYNTHETIC_BODY}, "UPSTREAM_ERROR")
            return calls
        found = await check("search_posts", {"query": TITLE, "limit": 5})
        assert any(row["id"] == 34 and row["url"] == "/#/posts/34" for row in found["items"])
        detail = await check("get_post", {"post_id": 34})
        post = detail["post"]
        assert post["title"] == TITLE and post["body"].strip() and isinstance(post["comments"], list)
        day = post["source_date"]
        dated = await check("search_posts", {"query": TITLE, "date_from": day, "date_to": day})
        assert any(row["id"] == 34 for row in dated["items"])
        empty = await check("search_posts", {"tag": "mcp-test-missing-tag-56", "query": TITLE})
        assert empty["items"] == []
        semantic = await check("search_posts", {"query": TITLE, "mode": "semantic"})
        assert any(row["id"] == 34 for row in semantic["items"]), semantic
        assert all(-1 <= row["similarity"] <= 1 for row in semantic["items"])
        tags = await check("suggest_tags", {"title": "작은 언어 모델 구현", "body": SYNTHETIC_BODY})
        assert 1 <= len(tags["existing_tags"]) + len(tags["new_tags"]) <= 5
        await check("search_posts", {"mode": "semantic"}, "INVALID_INPUT")
        await check("search_posts", {"date_from": "2026-12-16", "date_to": "2026-12-15"}, "INVALID_INPUT")
        await check("search_posts", {"limit": True}, "INVALID_INPUT")
        await check("get_post", {"post_id": 0}, "INVALID_INPUT")
        await check("get_post", {"post_id": 2**63-1}, "NOT_FOUND")
        await check("suggest_tags", {"title": "  ", "body": SYNTHETIC_BODY}, "INVALID_INPUT")
    return calls


async def main():
    inherited = {key: os.environ[key] for key in (
        "DATABASE_URL", "OPENAI_API_KEY", "OPENAI_LLM_MODEL", "OPENAI_EMBEDDING_MODEL",
        "OPENAI_EMBEDDING_DIMENSIONS", "RAG_CHUNK_SIZE", "RAG_CHUNK_OVERLAP",
    ) if key in os.environ}
    calls = await check_session(inherited)
    calls.update(await check_session({**inherited, "OPENAI_API_KEY": ""}, verify_failure=True))
    log = LOG_PATH.read_text(encoding="utf-8")
    rows = {row["call_id"]: row for line in log.splitlines() if (row := json.loads(line))}
    for call_id, (name, error) in calls.items():
        row = rows[call_id]
        assert set(row) == {"timestamp", "call_id", "tool", "status", "duration_ms", "result_count", "error_code"}
        assert row["tool"] == name and row["error_code"] == error and row["duration_ms"] >= 0
        assert row["status"] == ("error" if error else "ok")
    assert SYNTHETIC_BODY not in log and TITLE not in log
    print(f"MCP stdio: 3 tools, {len(calls)} calls, structured errors and sanitized logs passed")


if __name__ == "__main__":
    asyncio.run(main())
