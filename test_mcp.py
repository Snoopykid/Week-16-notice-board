"""MCP 서버를 띄워 tool 목록을 받고 호출해 본다.

    python test_mcp.py
"""
import asyncio
import json
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

SERVER = StdioServerParameters(
    command=sys.executable,  # 지금 쓰는 가상환경의 파이썬으로 서버를 띄운다.
    args=[str(Path(__file__).with_name("mcp_server.py"))],
    cwd=str(Path(__file__).parent),
)

# (설명, tool 이름, 입력)
CASES = [
    ("조회", "get_post", {"post_id": "p01"}),
    ("없는 ID", "get_post", {"post_id": "p999"}),
    ("빈 ID", "get_post", {"post_id": " "}),
    ("키워드", "search_posts", {"keyword": "스케줄링", "limit": 3}),
    ("태그", "search_posts", {"tag": "pintos", "limit": 3}),
    ("기간", "search_posts", {"date_from": "2026-12-07", "limit": 3}),
    ("결과 없음", "search_posts", {"keyword": "쿠버네티스"}),
    ("정규식 기호", "search_posts", {"keyword": "("}),
    ("조건 없음", "search_posts", {"keyword": "  "}),
    ("범위 밖", "search_posts", {"keyword": "DP", "limit": 0}),
    ("날짜 형식", "search_posts", {"date_from": "어제"}),
    ("기간 역전", "search_posts", {"date_from": "2026-12-10", "date_to": "2026-12-01"}),
    ("중복", "detect_duplicate", {"title": "문맥 교환 비용이 헷갈립니다",
                                "body": "프로세스와 스레드 차이를 공부했는데 문맥 교환 비용이 아직 헷갈립니다."}),
    ("새 글", "detect_duplicate", {"title": "TCP 3-way handshake는 왜 세 번인가요?"}),
    ("자기 제외", "detect_duplicate", {"title": "문맥 교환 비용은 왜 생기나요?", "exclude_post_id": "p17"}),
    ("빈 제목", "detect_duplicate", {"title": " "}),
    # 아래 태그·요약은 실행할 때마다 채팅 모델을 실제로 부른다.
    ("태그", "suggest_tags", {"title": "문맥 교환 비용이 헷갈립니다",
                             "body": "프로세스와 스레드의 문맥 교환 비용이 왜 다른지 모르겠습니다."}),
    ("태그 빈 제목", "suggest_tags", {"title": ""}),
    ("요약", "summarize_thread", {"post_id": "p03"}),
    ("요약 없는 ID", "summarize_thread", {"post_id": "p999"}),
]


async def main():
    async with stdio_client(SERVER) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()

            for tool in (await session.list_tools()).tools:
                print(f"[tool] {tool.name}: {tool.description}")
                print(f"       입력: {tool.inputSchema['properties']}")

            for label, name, arguments in CASES:
                result = await session.call_tool(name, arguments)
                text = json.dumps(json.loads(result.content[0].text), ensure_ascii=False)
                print(f"[{label}] {name} {arguments}\n       → {text[:300]}")


if __name__ == "__main__":
    asyncio.run(main())
