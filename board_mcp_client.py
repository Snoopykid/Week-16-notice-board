"""One lazy, reusable stdio connection for a Flask app process."""

import asyncio
import atexit
from concurrent.futures import CancelledError
import os
import sys
from pathlib import Path
from threading import Lock, Thread
from time import monotonic

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


class StdioBoard:
    def __init__(self, uri, database):
        self.params = StdioServerParameters(
            command=sys.executable, args=[str(Path(__file__).with_name('board_mcp.py'))],
            env={'BOARD_MONGODB_URI': uri, 'BOARD_MONGODB_DB': database,
                 **{key: os.environ[key] for key in ('OPENAI_API_KEY', 'OPENAI_CHAT_MODEL')
                    if key in os.environ}},
        )
        self.lock = Lock()
        self.thread = None
        self.closed = False

    def call(self, tool, arguments, deadline):
        with self.lock:
            if self.closed:
                return {'error': 'mcp_disconnected'}
            if self.thread is None:
                self.loop = asyncio.new_event_loop()
                self.queue = asyncio.Queue()
                self.thread = Thread(target=self._run, daemon=True, name='board-mcp')
                self.thread.start()
                atexit.register(self.close)
            pending = asyncio.run_coroutine_threadsafe(self._submit(tool, arguments, deadline), self.loop)
        try:
            return pending.result(timeout=max(0, deadline - monotonic()))
        except TimeoutError:
            pending.cancel()
            return {'error': 'deadline_exceeded'}
        except CancelledError:
            return {'error': 'mcp_disconnected'}

    async def _submit(self, tool, arguments, deadline):
        response = self.loop.create_future()
        await self.queue.put((tool, arguments, deadline, response))
        return await response

    def _run(self):
        self.worker = self.loop.create_task(self._serve())
        try:
            self.loop.run_until_complete(self.worker)
        except asyncio.CancelledError:
            pass
        finally:
            self.loop.close()

    async def _serve(self):
        # The task entering the SDK's contexts also owns calls and teardown.
        with open(os.devnull, 'w') as stderr:
            while True:
                item = await self.queue.get()
                if item is None:
                    return
                tool, arguments, deadline, response = item
                if response.done():
                    continue
                try:
                    async with stdio_client(self.params, errlog=stderr) as (read, write):
                        async with ClientSession(read, write) as session:
                            async with asyncio.timeout(min(12, deadline - monotonic())):
                                await session.initialize()
                            while True:
                                if not response.done():
                                    async with asyncio.timeout(deadline - monotonic()):
                                        result = await session.call_tool(tool, arguments)
                                    if not response.done():
                                        response.set_result(
                                            {'error': 'mcp_tool_error'} if result.isError else
                                            result.structuredContent or {'error': 'invalid_mcp_result'})
                                item = await self.queue.get()
                                if item is None:
                                    return
                                tool, arguments, deadline, response = item
                except Exception:
                    if not response.done():
                        response.set_result({'error': 'mcp_disconnected'})

    def close(self):
        with self.lock:
            if self.closed:
                return
            self.closed = True
            if self.thread is None:
                return
            self.loop.call_soon_threadsafe(self.queue.put_nowait, None)
        self.thread.join(timeout=2)
        if self.thread.is_alive():
            try:
                self.loop.call_soon_threadsafe(self.worker.cancel)
            except RuntimeError:
                pass
            self.thread.join(timeout=8)
        atexit.unregister(self.close)
