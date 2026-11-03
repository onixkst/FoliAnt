from __future__ import annotations

import asyncio
import platform
import sys
import time

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse

from .. import APP_NAME, __version__, platform_win
from ..config import SSE_PING_S
from ..core.events import CLOSE, format_sse
from ..ollama.status import probe
from .deps import svc

router = APIRouter()


@router.get("/ping")
async def ping(request: Request):
    """Без авторизации: нужен второму запуску, чтобы найти живой экземпляр."""
    cfg = svc(request).cfg
    return {"app": "doclens", "version": __version__, "instance": cfg.instance_id}


@router.get("/system/info")
async def system_info(request: Request):
    s = svc(request)
    try:
        import webview  # type: ignore[import-not-found]  # noqa: F401
        has_webview = True
    except Exception:
        has_webview = False
    return {
        "name": APP_NAME, "version": __version__, "demo": s.cfg.demo, "dev": s.cfg.dev,
        "platform": sys.platform, "python": platform.python_version(),
        "window_mode": s.cfg.window_mode, "pywebview_installed": has_webview,
        "webview2": platform_win.webview2_version(), "server_time": time.time(),
        "data_dir": str(s.cfg.data_dir), "fts5": s.db.has_fts5(), "schema_version": s.db.schema_version,
    }


@router.get("/ollama/status")
async def ollama_status(request: Request):
    return await probe(svc(request).settings.get("ollama.url"))


@router.post("/ui/bye")
async def ui_bye(request: Request):
    """Окно закрывается (sendBeacon). Реальное завершение решает idle-таймер."""
    svc(request).bus.last_client_change = time.monotonic()
    return {"ok": True}


@router.get("/events")
async def events(request: Request):
    s = svc(request)
    sub = s.bus.subscribe()

    def snapshot() -> str:
        return format_sse({"type": "snapshot", "data": {
            "tasks": s.tasks.snapshot(), "server_time": time.time(), "demo": s.cfg.demo}})

    async def gen():
        try:
            yield snapshot()
            while True:
                try:
                    ev = await asyncio.wait_for(sub.queue.get(), timeout=SSE_PING_S)
                except asyncio.TimeoutError:
                    yield ": ping\n\n"
                    continue
                if ev is CLOSE:
                    return
                if sub.overflowed:   # клиент отстал: отдаём свежий снимок вместо потерянных событий
                    sub.overflowed = False
                    while not sub.queue.empty():
                        sub.queue.get_nowait()
                    yield snapshot()
                    continue
                yield format_sse(ev)
        finally:
            s.bus.unsubscribe(sub)

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
