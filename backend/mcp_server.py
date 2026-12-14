import asyncio
import json

from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server
from mcp.types import CallToolResult, TextContent, Tool

from backend.mcp_schemas import SCHEMAS, output_schema
from backend.mcp_tools import call_tool

server = Server("ai-calendar")
DESCRIPTIONS = {
    "search_knowledge": "목표와 관련된 자료를 검색합니다.",
    "get_goal": "목표와 작업, 메모, 자료 상태를 조회합니다.",
    "list_events": "지정한 기간과 겹치는 일정을 조회합니다.",
    "schedule_tasks": "목표 마감 전 준비 작업을 배치해 제안합니다.",
}


@server.list_tools()
async def list_tools():
    return [
        Tool(name=name, description=DESCRIPTIONS[name], inputSchema=inputs, outputSchema=output_schema(data))
        for name, (inputs, data) in SCHEMAS.items()
    ]


# SDK의 기본 검증 오류 대신 업무 오류와 같은 구조를 반환한다.
@server.call_tool(validate_input=False)
async def handle_tool(name, arguments):
    result = await asyncio.to_thread(call_tool, name, arguments)
    return CallToolResult(
        structuredContent=result, isError=not result["ok"],
        content=[TextContent(type="text", text=json.dumps(result, ensure_ascii=False))],
    )


async def main():
    async with stdio_server() as (reader, writer):
        await server.run(reader, writer, server.create_initialization_options())


if __name__ == "__main__":
    asyncio.run(main())
