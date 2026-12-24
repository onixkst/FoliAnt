"""Шина событий для SSE: потокобезопасная публикация, очередь на каждого клиента."""
from __future__ import annotations

import asyncio
import json
import threading
import time
from dataclasses import dataclass, field
from typing import Any

from ..config import SSE_QUEUE_SIZE

CLOSE = object()  # сигнал клиенту: сервер завершается


@dataclass(eq=False)
class Subscriber:
    queue: asyncio.Queue
    overflowed: bool = False
    since: float = field(default_factory=time.time)


class EventBus:
    def __init__(self) -> None:
        self._subs: set[Subscriber] = set()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._loop_thread: int | None = None
        self._lock = threading.Lock()
        self.last_client_change = time.monotonic()

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop
        self._loop_thread = threading.get_ident()

    # --- клиенты ----------------------------------------------------------
    def subscribe(self) -> Subscriber:
        sub = Subscriber(asyncio.Queue(maxsize=SSE_QUEUE_SIZE))
        with self._lock:
            self._subs.add(sub)
            self.last_client_change = time.monotonic()
        return sub

    def unsubscribe(self, sub: Subscriber) -> None:
        with self._lock:
            self._subs.discard(sub)
            self.last_client_change = time.monotonic()

    @property
    def client_count(self) -> int:
        return len(self._subs)

    # --- публикация -------------------------------------------------------
    def publish(self, type_: str, data: dict[str, Any] | None = None) -> None:
        event = {"type": type_, "data": data or {}, "ts": time.time()}
        loop = self._loop
        if loop is None:
            return
        if threading.get_ident() == self._loop_thread:
            self._deliver(event)
        else:
            try:
                loop.call_soon_threadsafe(self._deliver, event)
            except RuntimeError:  # цикл закрыт
                pass

    def close_all(self) -> None:
        loop = self._loop
        if loop is None:
            return

        def _close() -> None:
            self._deliver(CLOSE)

        try:
            if threading.get_ident() == self._loop_thread:
                _close()
            else:
                loop.call_soon_threadsafe(_close)
        except RuntimeError:
            pass

    def _deliver(self, event: Any) -> None:
        with self._lock:
            subs = list(self._subs)
        for sub in subs:
            try:
                sub.queue.put_nowait(event)
            except asyncio.QueueFull:
                sub.overflowed = True  # клиент отстал: он получит новый snapshot


def format_sse(event: dict[str, Any]) -> str:
    payload = json.dumps(event["data"], ensure_ascii=False, separators=(",", ":"))
    return f"event: {event['type']}\ndata: {payload}\n\n"
