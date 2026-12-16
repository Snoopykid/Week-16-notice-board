"""실행 중인 Flask와 같은 DB에서 RAG와 MCP의 역할을 분리해 비교한다."""
import argparse
import asyncio
import json
import os
import sys
from urllib.request import urlopen

from google import genai
from google.genai import types
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from app import posts
from agent import HTTP_OPTIONS, ROOT
from rag import find_relevant_chunks


def compare_rag():
    question = "게시판 3주차 BFS와 DFS 개념 글의 예시에서 두 탐색의 정점 방문 순서를 각각 알려줘."
    print(question)
    with genai.Client(api_key=os.environ["GEMINI_API_KEY"], http_options=HTTP_OPTIONS) as client:
        ranked = find_relevant_chunks(question, client, posts.database.rag_chunks)
        context = "\n".join(chunk["text"] for _, chunk in ranked)
        print("검색 후보", [chunk["_id"] for _, chunk in ranked])
        for name, evidence in [("검색 없음", ""), ("검색 사용", context)]:
            response = client.models.generate_content(
                model="gemini-3.5-flash-lite",
                config=types.GenerateContentConfig(temperature=0),
                contents=f"게시판 원문에 근거해 한 문장으로 답하고 확인할 수 없으면 모른다고 하세요.\n질문: {question}\n자료: {evidence}",
            )
            print(name, response.text)


async def compare_mcp():
    base = os.getenv("JUNGLE_FLASK_URL", "http://127.0.0.1:5000").rstrip("/")
    post_id = "jungle13-concept-03"
    with urlopen(f"{base}/api/posts/{post_id}", timeout=10) as response:
        direct = json.load(response)
    server = StdioServerParameters(command=sys.executable, args=[str(ROOT / "mcp_server.py")],
                                   env={"JUNGLE_FLASK_URL": base})
    async with stdio_client(server) as streams:
        async with ClientSession(*streams) as session:
            await session.initialize()
            tools = (await session.list_tools()).tools
            print("발견한 도구와 입력", {t.name: list(t.inputSchema["properties"]) for t in tools})
            result = await session.call_tool("get_post", {"post_id": post_id})
            if result.isError:
                raise RuntimeError(result.content[0].text)
            payload = result.structuredContent or json.loads(result.content[0].text)
            if payload != direct:
                raise RuntimeError("직접 조회와 MCP 조회 결과를 확인하세요.")
            print("직접 호출  GET /api/posts/" + post_id)
            print("MCP 호출   get_post(post_id=" + post_id + ")")
            print("JSON 전체 일치 (본문·댓글 포함) =", payload == direct, direct["title"])
            for tool in tools:
                bad = await session.call_tool(tool.name, {k: " " for k in tool.inputSchema["required"]})
                if not bad.isError:
                    raise RuntimeError(f"{tool.name}에서 공백 입력을 허용했어요.")
                print("[검증 통과] 공백 입력 거절 ·", tool.name)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mcp-only", action="store_true", help="Gemini 요청 없이 MCP만 비교")
    args = parser.parse_args()
    asyncio.run(compare_mcp())
    if not args.mcp_only:
        compare_rag()
