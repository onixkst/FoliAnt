"""Сервис Docling: интерпретатор, воркер, кэш возможностей, история скорости."""
from __future__ import annotations

import json
import statistics
import time
from pathlib import Path
from typing import Any

from ..core.db import Database
from ..core.settings import SettingsStore
from . import interpreter, options
from .docs import DocStore
from .worker_manager import DoclingWorker, WorkerError, WorkerPool

ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_WORKER = ROOT / "workers" / "docling_worker.py"
PYTHON_CACHE_S = 60.0


class DoclingService:
    def __init__(self, settings: SettingsStore, db: Database, data_dir: Path):
        self.settings = settings
        self.db = db
        self.data_dir = data_dir
        self.store = DocStore(db)
        self.pool = WorkerPool()
        self.capabilities: dict[str, Any] | None = None
        self.last_check: dict[str, Any] | None = None
        self.ollama: Any = None
        self.on_converted: Any = None                # вызывается со списком готовых .md после успешной конвертации
        self._python_cache: tuple[str, float, tuple[str | None, str]] | None = None
        self._caps_file = data_dir / "docling_caps.json"
        self._load_caps()

    # --- настройки и пути -------------------------------------------------------
    def python(self) -> tuple[str | None, str]:
        """Интерпретатор Docling. Автопоиск запускает процессы Python (десятые доли секунды каждый), поэтому результат кэшируется."""
        configured = str(self.settings.get("docling.python") or "")
        now = time.monotonic()
        cached = self._python_cache
        if cached and cached[0] == configured and now - cached[1] < PYTHON_CACHE_S:
            return cached[2]
        found = interpreter.find_python(configured)
        if found[0] is not None or configured:        # «не найден» при автопоиске не кэшируем: пользователь мог только что установить
            self._python_cache = (configured, now, found)
        return found

    def worker_path(self) -> str:
        return str(self.settings.get("docling.worker") or DEFAULT_WORKER)

    def artifacts_path(self) -> str | None:
        configured = str(self.settings.get("docling.artifacts_path") or "").strip()
        if configured:
            return configured
        default = Path.home() / ".cache" / "docling" / "models"       # куда `docling-tools models download` кладёт модели
        return str(default) if default.is_dir() else None

    def output_dir(self) -> Path:
        configured = str(self.settings.get("docling.output_dir") or "").strip()
        return Path(configured) if configured else self.data_dir / "md"

    def env_extra(self) -> dict[str, str]:
        env = {}
        if self.settings.get("docling.offline"):
            env.update({"HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"})
        return env

    @property
    def worker_busy(self) -> bool:
        return self.pool._busy > 0

    async def release_if_idle(self) -> bool:
        """Закрыть «тёплый» воркер (освобождает ОЗУ и видеопамять, занятые моделями Docling). Занятый воркер не трогаем."""
        if self.pool.worker is None or self.worker_busy:
            return False
        await self.pool.close()
        return True

    def keep_warm_s(self) -> float:
        return float(self.settings.get("docling.keep_warm_min")) * 60

    def pipeline_options_for(self, opts: dict[str, Any]) -> dict[str, Any]:
        art = self.artifacts_path()
        return {**options.pipeline_options(opts), **({"artifacts_path": art} if art else {})}

    def pipeline_options(self) -> dict[str, Any]:
        """Опции для воркера: настройки конвертации + путь к моделям."""
        opts = options.pipeline_options(self.settings.get("docling.options"))
        art = self.artifacts_path()
        return {**opts, **({"artifacts_path": art} if art else {})}

    # --- возможности установленной версии (интроспекция) -----------------------------
    def _load_caps(self) -> None:
        try:
            self.capabilities = json.loads(self._caps_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.capabilities = None

    def remember_capabilities(self, caps: dict[str, Any] | None) -> None:
        if not caps:
            return
        self.capabilities = caps
        try:
            self._caps_file.parent.mkdir(parents=True, exist_ok=True)
            self._caps_file.write_text(json.dumps(caps, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass

    def status(self) -> dict[str, Any]:
        py, src = self.python()
        return {"python": py, "python_source": src, "worker_state": self.pool.state, "worker_path": self.worker_path(),
                "artifacts_path": self.artifacts_path(), "output_dir": str(self.output_dir()),
                "capabilities": self.capabilities, "availability": options.availability(self.capabilities),
                "last_check": self.last_check, "offline": bool(self.settings.get("docling.offline"))}

    async def acquire(self, log_cb) -> DoclingWorker:
        py, _ = self.python()
        if not py:
            raise WorkerError("python_missing", "интерпретатор Docling не найден")
        return await self.pool.acquire(py, self.worker_path(), self.env_extra(), log_cb)

    async def run_check(self, log_cb=lambda level, msg: None) -> dict[str, Any]:
        """Чек-лист установки. Запускает воркер выбранным интерпретатором (первый запуск — до минуты)."""
        w = await self.acquire(log_cb)
        try:
            ev = await w.check(self.artifacts_path())
        finally:
            self.pool.release(self.keep_warm_s())
        info = ev.get("info") or {}
        caps = {"page_range": bool(info.get("page_range")), "page_no_export": bool(info.get("page_no_export")),
                "page_break_placeholder": bool(info.get("page_break_placeholder")),
                "ocr_engines": [k for k, e in (info.get("ocr_engines") or {}).items() if e.get("usable")],
                "formats": info.get("input_formats", []), "pipeline_fields": info.get("pipeline_fields", []),
                "accelerator_devices": info.get("accelerator_devices", []), "table_modes": info.get("table_modes", []),
                "ocr_mode_values": info.get("ocr_mode_values", []),
                "ocr_langs": {k: e.get("langs") for k, e in (info.get("ocr_engines") or {}).items() if e.get("langs") is not None},
                "torch": info.get("torch"), "dist": info.get("dist"), "version": (info.get("dist") or {}).get("docling")
                or (info.get("dist") or {}).get("docling-slim"), "artifacts": info.get("artifacts")}
        self.remember_capabilities(caps)
        self.last_check = {"items": ev.get("items", []), "ts": __import__("time").time()}
        return {"items": ev.get("items", []), "capabilities": caps}

    async def run_trial(self, log_cb=lambda level, msg: None) -> dict[str, Any]:
        """Пробная инициализация: создать конвертер и загрузить модели в офлайн-режиме."""
        w = await self.acquire(log_cb)
        try:
            await w.init(self.pipeline_options())
            w.options_key = None
            return await w.trial()
        finally:
            self.pool.release(self.keep_warm_s())

    async def shutdown(self) -> None:
        await self.pool.close()

    # --- скорость по истории (для оценки времени в списке файлов) --------------------------
    def pages_per_min(self) -> float | None:
        """Скорость конвертации по истории: страниц в минуту (только реально обработанные шаги, без пропущенных файлов)."""
        ids = [r["id"] for r in self.db.query("SELECT id FROM tasks WHERE kind='docling.convert' AND state='done' "
                                              "ORDER BY created DESC LIMIT 10")]
        speeds = []
        for tid in ids:
            r = self.db.query_one("SELECT SUM(weight) AS w, SUM(seconds) AS s FROM task_steps WHERE task_id=?", (tid,))
            if r and r["w"] and r["s"] and r["w"] >= 5 and r["s"] > 0:
                speeds.append(r["w"] / r["s"] * 60)
        return statistics.median(speeds) if speeds else None
