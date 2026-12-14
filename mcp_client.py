"""Flask에서 MCP tool을 부르는 클라이언트.

MCP SDK는 비동기라서 전용 스레드의 이벤트 루프에서 연결 하나를 유지한다.
서버 프로세스는 처음 부를 때 띄우고 계속 재사용하며, 연결이 끊기면 새로 띄운다.
"""
import asyncio
import json
import logging
import os
import sys
import threading
from concurrent.futures import Future
from datetime import timedelta
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

logger = logging.getLogger("board.client")
TIMEOUT = 120  # 초. 채팅 모델을 부르는 tool의 재시도까지 기다린다.
SERVER = StdioServerParameters(
    command=sys.executable,
    args=[str(Path(__file__).with_name("mcp_server.py"))],
    cwd=str(Path(__file__).parent),
    env=dict(os.environ),  # 기본값은 환경 변수를 일부만 넘긴다. Flask와 같은 설정을 쓴다.
)

_lock = threading.Lock()
_loop = None
_connection = None  # (session, 종료 신호)


async def _serve(ready):
    """연결을 열고 종료 신호가 올 때까지 유지한다. 열고 닫는 일은 같은 태스크에서 해야 한다."""
    try:
        async with stdio_client(SERVER) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                stop = asyncio.Event()
                ready.set_result((session, stop))
                await stop.wait()
    except Exception as e:
        if not ready.done():
            ready.set_exception(e)


def _connect():
    global _loop, _connection
    with _lock:
        if _loop is None:
            _loop = asyncio.new_event_loop()
            threading.Thread(target=_loop.run_forever, daemon=True).start()
        if _connection is None:
            ready = Future()
            asyncio.run_coroutine_threadsafe(_serve(ready), _loop)
            _connection = ready.result(timeout=30)
        return _connection


def _disconnect(connection):
    global _connection
    with _lock:
        if _connection is connection:
            _loop.call_soon_threadsafe(connection[1].set)
            _connection = None


def run_with_session(task, timeout):
    """연결 하나를 이어 쓰는 작업 task(session)을 클라이언트의 이벤트 루프에서 실행한다.

    Agent가 MCP tool을 여러 번 부를 때 쓴다. 모델 호출 실패로 서버 프로세스를 버리지 않도록,
    연결이 살아 있는지는 시작할 때 ping으로만 확인한다.
    """
    for retry in (True, False):
        connection = _connect()
        try:
            asyncio.run_coroutine_threadsafe(connection[0].send_ping(), _loop).result(timeout=10)
            break
        except Exception:
            _disconnect(connection)
            if not retry:
                raise
    future = asyncio.run_coroutine_threadsafe(task(connection[0]), _loop)
    try:
        return future.result(timeout=timeout)
    except TimeoutError:
        future.cancel()
        _disconnect(connection)
        raise


def call_tool(name, arguments):
    """tool을 부르고 결과 dict를 돌려준다. tool의 실패는 {"error": ...}, 연결 실패는 예외다.

    서버 프로세스가 죽어 있었으면 새로 띄워 한 번만 다시 부른다. tool은 모두 읽기 전용이라 안전하다.
    시간 초과는 다시 부르지 않는다.
    """
    for retry in (True, False):
        connection = _connect()
        try:
            future = asyncio.run_coroutine_threadsafe(
                connection[0].call_tool(name, arguments,
                                        read_timeout_seconds=timedelta(seconds=TIMEOUT)), _loop)
            result = future.result(timeout=TIMEOUT + 5)
        except Exception as e:
            _disconnect(connection)
            timed_out = isinstance(e, TimeoutError) or getattr(getattr(e, "error", None), "code", None) == 408
            if timed_out or not retry:
                raise
            logger.warning("MCP 연결이 끊겨 다시 연결합니다: %r", e)
        else:
            return json.loads(result.content[0].text)
