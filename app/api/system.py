from __future__ import annotations

import asyncio
import platform
import sys
import time

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse

from .. import APP_NAME, APP_SLUG, __version__, platform_win
from ..config import SSE_PING_S
from ..core.events import CLOSE, format_sse
from .deps import err, svc

router = APIRouter()


@router.get("/ping")
async def ping(request: Request):
    """Без авторизации: нужен второму запуску, чтобы найти живой экземпляр."""
    cfg = svc(request).cfg
    return {"app": APP_SLUG, "version": __version__, "instance": cfg.instance_id}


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


def _label_children(s) -> list[dict]:
    """Процессы программы и их потребление ОЗУ: сама FoliAnt, воркер Docling, Ollama (если запущена программой), окно WebView."""
    import os

    import psutil
    me = psutil.Process(os.getpid())
    worker = s.docling.pool.worker
    docling_pid = worker.proc.pid if worker is not None and worker.proc is not None else None
    ollama_proc = getattr(s.ollama, "_proc", None)
    ollama_pid = ollama_proc.pid if ollama_proc is not None and ollama_proc.poll() is None else None
    rows: list[dict] = []

    def add(proc, label):
        try:
            rows.append({"pid": proc.pid, "label": label, "name": proc.name(), "rss_mb": round(proc.memory_info().rss / 1048576)})
        except (psutil.Error, OSError):
            pass

    add(me, "app")
    seen = {me.pid}
    for ch in me.children(recursive=True):
        seen.add(ch.pid)
        try:
            name = ch.name().lower()
        except psutil.Error:
            continue
        label = ("docling" if ch.pid == docling_pid else "ollama" if ch.pid == ollama_pid or name.startswith("ollama")
                 else "webview" if "webview" in name or "msedge" in name else "child")
        add(ch, label)
    for proc in psutil.process_iter(["name"]):        # Ollama, запущенная не программой (служба/трей) — для полноты картины
        nm = (proc.info.get("name") or "").lower()
        if proc.pid not in seen and nm.startswith("ollama"):
            add(proc, "ollama_external")
    return rows


def _ram_info() -> dict:
    """Оперативная память машины целиком (не только программы): всего, занято, доступно, подкачка."""
    import psutil
    vm = psutil.virtual_memory()
    swap = psutil.swap_memory()
    mb = lambda n: round(n / 1048576)  # noqa: E731
    return {"total_mb": mb(vm.total), "available_mb": mb(vm.available), "used_mb": mb(vm.total - vm.available),
            "percent": round(100 * (vm.total - vm.available) / vm.total, 1) if vm.total else 0.0,
            "swap_total_mb": mb(swap.total), "swap_used_mb": mb(swap.used)}


@router.get("/system/memory")
async def system_memory(request: Request):
    """Кто занимает память: ОЗУ машины, процессы программы и модели, загруженные в Ollama."""
    s = svc(request)
    rows = await asyncio.to_thread(_label_children, s)
    ram = await asyncio.to_thread(_ram_info)
    try:
        ps = await s.ollama.ps()
    except Exception:  # noqa: BLE001 — Ollama может быть остановлена
        ps = []
    return {"ram": ram, "processes": rows, "total_mb": sum(r["rss_mb"] for r in rows if r["label"] != "ollama_external"),
            "docling_worker": s.docling.pool.state, "docling_busy": s.docling.worker_busy,
            "keep_warm_min": s.settings.get("docling.keep_warm_min"),
            "ollama_models": [{"name": p.get("name"), "size": p.get("size"), "size_vram": p.get("size_vram"),
                               "expires_at": p.get("expires_at")} for p in ps]}


@router.post("/system/release")
async def system_release(request: Request, body: dict):
    """Освободить память вручную: `target` = docling | ollama | all. Занятый воркер Docling не закрываем."""
    import gc
    s = svc(request)
    target = body.get("target", "all")
    if target not in ("docling", "ollama", "all"):
        raise err(422, "bad_target", str(target))
    done: dict[str, object] = {}
    if target in ("docling", "all"):
        if s.docling.worker_busy:
            if target == "docling":
                raise err(409, "docling_busy", "Docling сейчас работает")
            done["docling"] = "busy"
        else:
            done["docling"] = await s.docling.release_if_idle()
    if target in ("ollama", "all"):
        names = []
        try:
            for p in await s.ollama.ps():
                await s.ollama.client.unload(p["name"])
                names.append(p["name"])
        except Exception as exc:  # noqa: BLE001
            done["ollama_error"] = str(exc)[:200]
        done["ollama"] = names
    gc.collect()
    return done
