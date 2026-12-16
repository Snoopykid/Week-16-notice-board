import json
import logging
import os
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError

mcp = FastMCP("정글 학습 게시판")
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)
FLASK_URL = os.getenv("JUNGLE_FLASK_URL", "http://127.0.0.1:5000").rstrip("/")


def api_failure(error):
    try:
        message = json.load(error).get("error")
        if isinstance(message, str) and message:
            return ToolError(message)
    except (ValueError, AttributeError):
        pass
    return ToolError(f"게시판 요청을 처리하지 못했어요 (HTTP {error.code}).")

@mcp.tool()
def get_post(post_id: str) -> dict:
    """글 ID로 게시글 한 편의 제목, 본문, 댓글을 조회한다."""
    # get_post 함수 안
    logger.info("MCP tool=get_post post_id=%r", post_id)
    post_id = post_id.strip()
    if not post_id:
        raise ToolError("게시글 ID를 입력해 주세요.")

    url = f"{FLASK_URL}/api/posts/{quote(post_id, safe='')}"

    try:
        with urlopen(url, timeout=5) as response:
            return json.load(response)
    except HTTPError as error:
        if error.code == 404:
            raise ToolError(f"게시글을 찾을 수 없어요. 글 ID {post_id}") from error
        raise ToolError(f"게시판 조회에 실패했어요. HTTP {error.code}") from error
    except (URLError, TimeoutError) as error:
        raise ToolError("Flask 게시판 서버에 연결하지 못했어요.") from error

@mcp.tool()
def search_posts(
    query: str,
    tag: str | None = None,
    start: str | None = None,
    end: str | None = None,
) -> list[dict]:
    """검색어로 관련 글을 찾는다. 태그와 한국 시간 기준 작성일(YYYY-MM-DD)은 선택 조건이다."""
    logger.info(
        "MCP tool=search_posts query_length=%d tag=%s start=%s end=%s",
        len(query), bool(tag), bool(start), bool(end),
    )

    query = query.strip()
    if not query:
        raise ToolError("검색어를 입력해 주세요.")

    values = {"q": query}
    for key, value in (("tag", tag), ("start", start), ("end", end)):
        if value and value.strip():
            values[key] = value.strip()

    url = f"{FLASK_URL}/api/posts/search?{urlencode(values)}"
    try:
        with urlopen(url, timeout=30) as response:
            return json.load(response)
    except HTTPError as error:
        raise api_failure(error) from error
    except (URLError, TimeoutError) as error:
        raise ToolError("Flask 게시판 검색 API에 연결하지 못했어요.") from error

@mcp.tool()
def suggest_tags(title: str, body: str) -> dict:
    """게시글 초안의 제목과 본문을 받아 관련 태그를 최대 5개 추천한다."""
    logger.info("MCP tool=suggest_tags")
    title = title.strip()
    body = body.strip()

    if not title:
        raise ToolError("제목을 입력해 주세요.")
    if not body:
        raise ToolError("본문을 입력해 주세요.")

    payload = json.dumps({"title": title, "body": body}).encode("utf-8")
    req = Request(
        f"{FLASK_URL}/api/posts/suggest-tags",
        data=payload,
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )

    try:
        with urlopen(req, timeout=60) as response:
            return json.load(response)
    except HTTPError as error:
        raise api_failure(error) from error
    except (URLError, TimeoutError) as error:
        raise ToolError("Flask 태그 추천 API의 응답을 받지 못했어요.") from error


@mcp.tool()
def get_board_activity(start: str, end: str) -> dict:
    """한국 시간 기준 날짜 범위의 게시글 수, 많이 사용된 태그와 참고 글을 조회한다."""
    logger.info("MCP tool=get_board_activity")
    if not start.strip() or not end.strip():
        raise ToolError("집계 시작일과 종료일을 입력해 주세요.")

    params = urlencode({"start": start.strip(), "end": end.strip()})
    try:
        with urlopen(f"{FLASK_URL}/api/posts/activity?{params}", timeout=10) as response:
            return json.load(response)
    except HTTPError as error:
        raise api_failure(error) from error
    except (URLError, TimeoutError) as error:
        raise ToolError("Flask의 게시판 활동 API에 연결하지 못했어요.") from error


if __name__ == "__main__":
    mcp.run(transport="stdio")
