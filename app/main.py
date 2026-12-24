"""Создание приложения FastAPI."""
from __future__ import annotations

import asyncio
import html
import mimetypes
import time
from collections.abc import Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles

from . import APP_NAME, __version__, get_logger
from .api import app_api, docling_api, fs_api, history_api, index_api, library_api, ollama_api, search_api, settings_api, system, tasks_api
from .config import AppConfig
from .core.db import Database
from .core.events import EventBus
from .core.settings import SettingsStore
from .core.tasks import ACTIVE_STATES, TaskManager
from .demo import DemoRuntime
from .docling import tasks as docling_tasks
from .docling.service import DoclingService
from .ollama.service import OllamaService
from .scan import compare as scan_compare, engine as scan_engine
from .templates_store import TemplateStore
from .rag import indexer as rag_indexer, search_tasks as rag_tasks
from .demo import task as demo_task
from .security import SecurityMiddleware
from .services import Services
from .window import WindowControl


def _fix_mimetypes() -> None:
    """На Windows mimetypes читает реестр, где .js бывает text/plain — ES-модули тогда не загрузятся."""
    for ext, mime in ((".js", "text/javascript"), (".mjs", "text/javascript"), (".css", "text/css"),
                      (".json", "application/json"), (".svg", "image/svg+xml"), (".ico", "image/x-icon"), (".wasm", "application/wasm")):
        mimetypes.add_type(mime, ext)


async def _step(name: str, coro, timeout: float) -> None:
    t0 = time.monotonic()
    try:
        await asyncio.wait_for(coro, timeout)
    except asyncio.TimeoutError:
        get_logger("exit").error("остановка «%s» не уложилась в %.0f с — пропускаем", name, timeout)
    except Exception:  # noqa: BLE001
        get_logger("exit").exception("остановка «%s» завершилась ошибкой", name)
    else:
        get_logger("exit").info("остановка «%s»: %.1f с", name, time.monotonic() - t0)


def create_app(cfg: AppConfig) -> FastAPI:
    _fix_mimetypes()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        cfg.ensure_dirs()
        db = Database(cfg.db_path)
        bus = EventBus()
        demo: DemoRuntime | None = None
        overrides: dict = {}
        if cfg.demo:
            demo = DemoRuntime(cfg.root)
            overrides = await asyncio.to_thread(demo.start)
        settings = SettingsStore(db, bus, overrides)
        tasks = TaskManager(db, bus, settings, cfg.logs_dir)
        if cfg.demo or cfg.dev:
            tasks.register(demo_task.KIND)
        ollama = OllamaService(settings)
        docling = DoclingService(settings, db, cfg.data_dir)
        docling.ollama = ollama                      # для выгрузки моделей Ollama перед конвертацией на GPU
        app.state.svc = Services(cfg=cfg, db=db, bus=bus, settings=settings, tasks=tasks, ollama=ollama, docling=docling, demo=demo)
        tasks.register(docling_tasks.convert_kind(docling))
        tasks.register(docling_tasks.redo_kind(docling))
        tasks.register(scan_engine.scan_kind(ollama, db, docling))
        tasks.register(scan_compare.compare_kind(ollama, db, docling))
        tasks.register(rag_indexer.index_kind(ollama, db))
        docling.on_converted = lambda paths: rag_indexer.queue_after_convert(tasks, settings, paths)
        tasks.register(rag_tasks.rag_kind(ollama, db))
        tasks.register(rag_tasks.words_kind(db))
        TemplateStore(db).seed()
        await tasks.start()
        watcher = asyncio.create_task(_idle_watcher(app, cfg, bus, tasks))
        try:
            yield
        finally:
            watcher.cancel()
            bus.close_all()
            # каждый шаг ограничен по времени: зависание любого не должно оставить процесс в памяти
            await _step("tasks", tasks.stop(), 12)
            await _step("docling", docling.shutdown(), 12)
            await _step("ollama", ollama.shutdown(), 15)
            if demo is not None:
                await _step("demo", asyncio.to_thread(demo.stop), 10)
            db.close()

    app = FastAPI(title=APP_NAME, version=__version__, lifespan=lifespan,
                  docs_url="/api/docs" if cfg.dev else None, redoc_url=None,
                  openapi_url="/api/openapi.json" if cfg.dev else None)
    app.state.request_exit = lambda: None   # подменяет ServerThread
    app.state.window = WindowControl()
    app.include_router(system.router, prefix="/api")
    app.include_router(settings_api.router, prefix="/api")
    app.include_router(tasks_api.router, prefix="/api")
    app.include_router(fs_api.router, prefix="/api")
    app.include_router(app_api.router, prefix="/api")
    app.include_router(ollama_api.router, prefix="/api")
    app.include_router(docling_api.router, prefix="/api")
    app.include_router(search_api.router, prefix="/api")
    app.include_router(index_api.router, prefix="/api")
    app.include_router(history_api.router, prefix="/api")
    app.include_router(library_api.router, prefix="/api")
    @app.get("/", include_in_schema=False)
    @app.get("/index.html", include_in_schema=False)
    async def index() -> HTMLResponse:
        """Главная страница: название программы подставляется в заголовок из `app/__init__.py`."""
        text = (cfg.static_dir / "index.html").read_text(encoding="utf-8")
        return HTMLResponse(text.replace("{{APP_NAME}}", html.escape(APP_NAME)))

    app.mount("/", StaticFiles(directory=cfg.static_dir, html=True), name="static")
    app.add_middleware(SecurityMiddleware, token=cfg.token)
    return app


async def _idle_watcher(app: FastAPI, cfg: AppConfig, bus: EventBus, tasks: TaskManager) -> None:
    """Режимы без слежения за окном: выходим, когда нет клиентов и активных задач `idle_exit_s` секунд."""
    started = time.monotonic()
    try:
        while True:
            await asyncio.sleep(1.0)
            limit = cfg.idle_exit_s
            if limit <= 0:
                continue
            busy = any(v["state"] in ACTIVE_STATES for v in tasks.snapshot(recent=0))
            if bus.client_count > 0 or busy:
                continue
            quiet_since = max(bus.last_client_change, started)
            if time.monotonic() - quiet_since >= limit:
                exit_cb: Callable[[], None] = app.state.request_exit
                exit_cb()
                return
    except asyncio.CancelledError:
        pass
