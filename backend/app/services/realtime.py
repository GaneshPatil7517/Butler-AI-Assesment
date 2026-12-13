import asyncio
from collections.abc import AsyncIterator
import json
from typing import Any


class BoardBroadcaster:
    """In-memory pub/sub broadcaster for Server-Sent Events (SSE) board updates."""

    def __init__(self) -> None:
        self._subscribers: set[asyncio.Queue[str]] = set()
        self._loop: asyncio.AbstractEventLoop | None = None

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    def publish(self, reason: str, room_number: str | None = None) -> None:
        if not self._subscribers:
            return
        payload = json.dumps({"reason": reason, "room_number": room_number})

        def _enqueue() -> None:
            for queue in list(self._subscribers):
                if queue.full():
                    try:
                        queue.get_nowait()
                    except asyncio.QueueEmpty:
                        pass
                try:
                    queue.put_nowait(payload)
                except asyncio.QueueFull:
                    pass

        if self._loop is not None and self._loop.is_running():
            try:
                running = asyncio.get_running_loop()
            except RuntimeError:
                running = None
            if running is self._loop:
                _enqueue()
            else:
                self._loop.call_soon_threadsafe(_enqueue)

    async def subscribe(self) -> AsyncIterator[str]:
        if self._loop is None:
            self._loop = asyncio.get_running_loop()
        queue: asyncio.Queue[str] = asyncio.Queue(maxsize=16)
        self._subscribers.add(queue)
        try:
            yield 'event: connected\ndata: {"status":"ok"}\n\n'
            while True:
                try:
                    payload = await asyncio.wait_for(queue.get(), timeout=25.0)
                    yield f"data: {payload}\n\n"
                except asyncio.TimeoutError:
                    # Keep Caddy / browser HTTP connections alive across idle periods
                    yield ": keepalive\n\n"
        finally:
            self._subscribers.discard(queue)


def sse_headers() -> dict[str, Any]:
    return {
        "Cache-Control": "no-cache",
        "Connection": "keep-alive",
        "X-Accel-Buffering": "no",
    }
