"""Сервис Ollama в приложении: клиент по настройкам, статус, запуск/остановка `ollama serve`, каталог моделей, GPU."""
from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from .. import platform_win
from ..core.settings import SettingsStore
from .client import OllamaClient, OllamaDown, OllamaError
from .gpu import GpuResult, query_gpus
from .models import ModelCatalog, ModelInfo
from .vram import available_vram_mb

GPU_CACHE_S = 3.0


def default_exe_candidates(env: dict[str, str] | None = None) -> list[str]:
    e = os.environ if env is None else env
    base = e.get("LOCALAPPDATA", "")
    out = []
    if base:
        out.append(str(Path(base) / "Programs" / "Ollama" / "ollama.exe"))
    for pf in (e.get("ProgramFiles"), e.get("ProgramFiles(x86)")):
        if pf:
            out.append(str(Path(pf) / "Ollama" / "ollama.exe"))
    return out


class OllamaService:
    def __init__(self, settings: SettingsStore, *, gpu_query=query_gpus):
        self.settings = settings
        self.catalog = ModelCatalog()
        self._client: OllamaClient | None = None
        self._client_key: tuple | None = None
        self._proc: subprocess.Popen | None = None
        self._gpu_query = gpu_query
        self._gpu_cache: tuple[float, GpuResult] | None = None
        self.last_error: str | None = None

    # --- клиент ------------------------------------------------------------
    @property
    def url(self) -> str:
        return str(self.settings.get("ollama.url")).rstrip("/")

    @property
    def client(self) -> OllamaClient:
        key = (self.url, int(self.settings.get("ollama.timeout_s")))
        if self._client is None or self._client_key != key:
            if self._client is not None:
                asyncio.get_running_loop().create_task(self._client.aclose())
            self._client = OllamaClient(self.url, timeout_s=float(key[1]))
            self._client_key = key
        return self._client

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    # --- статус -------------------------------------------------------------
    def find_exe(self, *, which=shutil.which, exists=os.path.exists) -> str | None:
        configured = str(self.settings.get("ollama.exe") or "").strip()
        if configured:
            return configured if exists(configured) else None
        found = which("ollama")
        if found:
            return found
        if platform_win.is_windows():
            for c in default_exe_candidates():
                if exists(c):
                    return c
        return None

    @property
    def started_by_app(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    async def status(self) -> dict[str, Any]:
        exe = self.find_exe()
        base = {"url": self.url, "exe": exe, "started_by_app": self.started_by_app, "can_start": exe is not None}
        try:
            version = await self.client.version(timeout=1.5)
            return {**base, "state": "connected", "version": version}
        except OllamaDown as exc:
            return {**base, "state": "down" if exe else "not_found", "error": str(exc)}
        except OllamaError as exc:
            return {**base, "state": "down", "error": str(exc)}

    # --- запуск / остановка --------------------------------------------------
    def server_env(self) -> dict[str, str]:
        """Окружение для `ollama serve`: UTF-8, OLLAMA_HOST по адресу из настроек и выбранные переменные памяти."""
        u = urlparse(self.url)
        extra = {"OLLAMA_HOST": f"{u.hostname or '127.0.0.1'}:{u.port or 11434}"}
        extra.update({str(k): str(v) for k, v in (self.settings.get("ollama.server_env") or {}).items()})
        return platform_win.utf8_env(extra=extra)

    async def start_server(self, wait_s: float = 25.0) -> dict[str, Any]:
        st = await self.status()
        if st["state"] == "connected":
            return st
        exe = self.find_exe()
        if exe is None:
            raise OllamaError("exe_not_found", "ollama не найдена: укажите путь в настройках")
        if self.started_by_app:
            raise OllamaError("already_starting", "сервер уже запускается")
        survive = not self.settings.get("ollama.stop_on_exit")      # сервер должен пережить программу → вне задания «убить всё»
        popen_args = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=self.server_env(),
                          cwd=tempfile.gettempdir())
        try:
            self._proc = subprocess.Popen([exe, "serve"], **popen_args, **platform_win.hidden_popen_kwargs(breakaway=survive))
        except OSError:
            if not survive:
                raise
            self._proc = subprocess.Popen([exe, "serve"], **popen_args, **platform_win.hidden_popen_kwargs())
        deadline = time.monotonic() + wait_s
        while time.monotonic() < deadline:
            if self._proc.poll() is not None:
                code = self._proc.returncode
                self._proc = None
                raise OllamaError("exited", f"ollama serve завершилась с кодом {code} (порт занят или неверная конфигурация)")
            st = await self.status()
            if st["state"] == "connected":
                return st
            await asyncio.sleep(0.4)
        raise OllamaError("start_timeout", f"сервер не ответил за {wait_s:.0f} с")

    async def stop_server(self) -> bool:
        """Остановить только тот сервер, который запустило приложение."""
        proc = self._proc
        if proc is None or proc.poll() is not None:
            self._proc = None
            return False
        await asyncio.to_thread(platform_win.kill_process_tree, proc.pid)
        try:
            await asyncio.to_thread(proc.wait, 10)
        except subprocess.TimeoutExpired:
            pass
        self._proc = None
        return True

    async def shutdown(self) -> None:
        if self.settings.get("ollama.stop_on_exit"):
            await self.stop_server()
        await self.aclose()

    # --- модели ------------------------------------------------------------
    def kind_overrides(self) -> dict[str, str]:
        return dict(self.settings.get("models.kind_overrides") or {})

    async def models(self, refresh: bool = True) -> list[ModelInfo]:
        if refresh or not self.catalog.models:
            await self.catalog.refresh(self.client, self.kind_overrides())
        else:
            self.catalog.reclassify(self.kind_overrides())
        return self.catalog.models

    async def ps(self) -> list[dict[str, Any]]:
        return await self.client.ps()

    # --- GPU ------------------------------------------------------------------
    async def gpu(self, fresh: bool = False) -> GpuResult:
        now = time.monotonic()
        if not fresh and self._gpu_cache and now - self._gpu_cache[0] < GPU_CACHE_S:
            return self._gpu_cache[1]
        res = await self._gpu_query()
        self._gpu_cache = (now, res)
        return res

    async def available_vram_mb(self, ps: list[dict[str, Any]] | None = None) -> tuple[float | None, GpuResult]:
        res = await self.gpu()
        gpu = None
        if res.state == "ok" and res.gpus:
            idx = min(int(self.settings.get("gpu.index")), len(res.gpus) - 1)
            gpu = res.gpus[idx]
        if ps is None:
            try:
                ps = await self.ps()
            except OllamaError:
                ps = []
        avail = available_vram_mb(gpu.free_mb if gpu else None, gpu.total_mb if gpu else None, ps,
                                  float(self.settings.get("gpu.manual_vram_gb")))
        return avail, res
