"""Lightweight async pub/sub broker for Server-Sent Events (SSE)."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator


class EventBroker:
    """Broadcasts state-change notifications to connected SSE clients."""

    def __init__(self) -> None:
        self._subscribers: set[asyncio.Queue[str]] = set()

    def subscribe(self) -> asyncio.Queue[str]:
        queue: asyncio.Queue[str] = asyncio.Queue(maxsize=32)
        self._subscribers.add(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue[str]) -> None:
        self._subscribers.discard(queue)

    def publish(self, event_name: str = "state_changed") -> None:
        stale: list[asyncio.Queue[str]] = []
        for queue in self._subscribers:
            try:
                queue.put_nowait(event_name)
            except asyncio.QueueFull:
                stale.append(queue)
        for queue in stale:
            self._subscribers.discard(queue)

    async def stream(self) -> AsyncIterator[str]:
        queue = self.subscribe()
        try:
            yield "event: connected\ndata: ok\n\n"
            while True:
                try:
                    event_name = await asyncio.wait_for(queue.get(), timeout=20.0)
                    yield f"event: {event_name}\ndata: refresh\n\n"
                except asyncio.TimeoutError:
                    yield ": keep-alive\n\n"
        finally:
            self.unsubscribe(queue)
