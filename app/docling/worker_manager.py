"""Управление процессом воркера Docling (п. 6.5 ТЗ): JSON-lines по stdin/stdout, «тёплый» воркер, отмена убийством дерева."""
from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .. import platform_win

LogCb = Callable[[str, str], None]
# Предел одной строки канала. По умолчанию у asyncio 64 КиБ, а ответ `converted` с Markdown порции страниц бывает мегабайтами.
STREAM_LIMIT = 1 << 30


def _neutral_cwd() -> str:
    """Рабочая папка дочерних процессов — системная временная, а не папка программы: забытый процесс не будет держать её занятой."""
    import tempfile
    return tempfile.gettempdir()


class WorkerError(Exception):
    def __init__(self, code: str, message: str = "", traceback: str = ""):
        super().__init__(message or code)
        self.code = code
        self.traceback = traceback


class DoclingWorker:
    """Один процесс воркера. Запросы выполняются строго по очереди (воркер однопоточный)."""

    def __init__(self, python: str, worker_path: str | Path, *, env_extra: dict[str, str] | None = None,
                 log_cb: LogCb | None = None):
        self.python = python
        self.worker_path = str(worker_path)
        self.env_extra = env_extra or {}
        self.log_cb = log_cb or (lambda level, msg: None)
        self.proc: asyncio.subprocess.Process | None = None
        self._events: asyncio.Queue = asyncio.Queue()
        self._readers: list[asyncio.Task] = []
        self._lock = asyncio.Lock()
        self.hello: dict[str, Any] | None = None
        self.capabilities: dict[str, Any] | None = None
        self.options_key: str | None = None
        self.last_used = time.monotonic()

    # --- жизненный цикл --------------------------------------------------------
    @property
    def alive(self) -> bool:
        return self.proc is not None and self.proc.returncode is None

    async def start(self, timeout: float = 60.0) -> dict[str, Any]:
        env = platform_win.utf8_env(extra={"PYTHONUNBUFFERED": "1", **self.env_extra})
        try:
            self.proc = await asyncio.create_subprocess_exec(
                self.python, self.worker_path, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE, env=env, limit=STREAM_LIMIT, cwd=_neutral_cwd(),
                **platform_win.hidden_popen_kwargs())
        except OSError as exc:
            raise WorkerError("spawn_failed", f"{self.python}: {exc}") from exc
        self._events = asyncio.Queue()
        self._readers = [asyncio.create_task(self._read_stdout()), asyncio.create_task(self._read_stderr())]
        try:
            self.hello = await self._next({"hello"}, None, timeout)
        except BaseException:
            await self.kill()
            raise
        return self.hello

    async def _read_stdout(self) -> None:
        assert self.proc and self.proc.stdout
        try:
            while True:
                try:
                    raw = await self.proc.stdout.readline()
                except (ValueError, asyncio.LimitOverrunError) as exc:      # строка длиннее предела: не молчим
                    self.log_cb("error", f"worker stdout: слишком длинная строка ({exc})")
                    await self._events.put({"type": "__eof__", "reason": "line_too_long"})
                    return
                if not raw:
                    break
                line = raw.decode("utf-8", "replace").strip()
                if not line:
                    continue
                try:
                    ev = json.loads(line)
                except ValueError:
                    self.log_cb("warn", f"worker stdout (not JSON): {line[:200]}")
                    continue
                if ev.get("type") == "log":
                    self.log_cb(ev.get("level", "info"), ev.get("message", ""))
                    continue
                await self._events.put(ev)
        finally:
            await self._events.put({"type": "__eof__"})

    async def _read_stderr(self) -> None:
        assert self.proc and self.proc.stderr
        while True:
            raw = await self.proc.stderr.readline()
            if not raw:
                break
            text = raw.decode("utf-8", "replace").rstrip()
            if text:
                self.log_cb("warn" if any(w in text.lower() for w in ("error", "warning", "failed")) else "info", f"[docling] {text}")

    async def _next(self, expect: set[str], rid: Any, timeout: float | None) -> dict[str, Any]:
        """Ждать событие нужного типа; `error` с тем же id (или без id) превращается в WorkerError."""
        while True:
            try:
                ev = await asyncio.wait_for(self._events.get(), timeout)
            except asyncio.TimeoutError as exc:
                raise WorkerError("timeout", f"воркер не ответил за {timeout:.0f} с") from exc
            t = ev.get("type")
            if t == "__eof__":
                if ev.get("reason") == "line_too_long":
                    raise WorkerError("protocol_error", "ответ воркера не поместился в канал (слишком длинная строка)")
                code = await self._exit_code()
                raise WorkerError("worker_died", f"процесс воркера завершился (код {code})")
            if t == "error" and (rid is None or ev.get("id") in (None, rid)):
                raise WorkerError("worker_error", ev.get("message", "error"), ev.get("traceback", ""))
            if t in expect:
                return ev
            # события других запросов (запоздалые) пропускаем

    async def _exit_code(self) -> int | None:
        """Код завершения: после закрытия stdout процесс мог ещё не успеть завершиться — чуть подождём, чтобы не писать `None`."""
        if self.proc is None:
            return None
        try:
            return await asyncio.wait_for(self.proc.wait(), 3)
        except asyncio.TimeoutError:
            return None

    async def request(self, msg: dict[str, Any], expect: set[str], timeout: float | None = None) -> dict[str, Any]:
        """Отправить команду и дождаться ответа. Отмена задачи или таймаут убивают воркер (прервать Docling иначе нельзя)."""
        async with self._lock:
            if not self.alive:
                raise WorkerError("worker_died", "воркер не запущен")
            self.last_used = time.monotonic()
            try:
                assert self.proc and self.proc.stdin
                self.proc.stdin.write((json.dumps(msg, ensure_ascii=False) + "\n").encode("utf-8"))
                await self.proc.stdin.drain()
                ev = await self._next(expect, msg.get("id"), timeout)
            except asyncio.CancelledError:
                await self.kill()
                raise
            except WorkerError as exc:
                if exc.code in ("timeout", "worker_died", "protocol_error"):
                    await self.kill()
                raise
            except (BrokenPipeError, ConnectionResetError) as exc:
                await self.kill()
                raise WorkerError("worker_died", "потеряна связь с воркером") from exc
            self.last_used = time.monotonic()
            return ev

    # --- команды ------------------------------------------------------------------
    async def check(self, artifacts_path: str | None = None, timeout: float = 180.0) -> dict[str, Any]:
        return await self.request({"cmd": "check", "artifacts_path": artifacts_path}, {"check_result"}, timeout)

    async def init(self, options: dict[str, Any], timeout: float = 300.0) -> dict[str, Any]:
        ev = await self.request({"cmd": "init", "options": options}, {"initialized"}, timeout)
        self.capabilities = ev.get("capabilities")
        return ev

    async def trial(self, timeout: float = 900.0) -> dict[str, Any]:
        return await self.request({"cmd": "trial"}, {"trial_result"}, timeout)

    async def count_pages(self, path: str, timeout: float = 120.0) -> int | None:
        ev = await self.request({"cmd": "count_pages", "path": path}, {"pages_counted"}, timeout)
        return ev.get("pages")

    async def convert(self, cid: str, path: str, pages: list[int] | None, *, options_override: dict[str, Any] | None = None,
                      extra_out: dict[str, str] | None = None, timeout: float | None = None) -> dict[str, Any]:
        return await self.request({"cmd": "convert", "id": cid, "path": path, "pages": pages,
                                   "options_override": options_override, "extra_out": extra_out}, {"converted"}, timeout)

    async def kill(self) -> None:
        proc, self.proc = self.proc, None
        if proc is not None and proc.returncode is None:
            await asyncio.to_thread(platform_win.kill_process_tree, proc.pid)
            try:
                await asyncio.wait_for(proc.wait(), 10)
            except asyncio.TimeoutError:
                pass
        for t in self._readers:
            t.cancel()
        self._readers = []

    async def shutdown(self) -> None:
        if self.alive:
            try:
                assert self.proc and self.proc.stdin
                self.proc.stdin.write(b'{"cmd":"shutdown"}\n')
                await self.proc.stdin.drain()
                await asyncio.wait_for(self.proc.wait(), 10)
            except (asyncio.TimeoutError, BrokenPipeError, ConnectionResetError, OSError):
                pass
        await self.kill()


class WorkerPool:
    """«Тёплый» воркер между задачами: держим процесс `keep_warm_s` секунд после последнего использования (п. 6.5 ТЗ)."""

    def __init__(self) -> None:
        self.worker: DoclingWorker | None = None
        self._key: tuple | None = None
        self._idle_task: asyncio.Task | None = None
        self._busy = 0

    async def acquire(self, python: str, worker_path: str, env_extra: dict[str, str], log_cb: LogCb) -> DoclingWorker:
        key = (python, worker_path, tuple(sorted(env_extra.items())))
        if self._idle_task:
            self._idle_task.cancel()
            self._idle_task = None
        if self.worker is not None and (not self.worker.alive or self._key != key):
            await self.worker.shutdown()
            self.worker = None
        if self.worker is None:
            self.worker = DoclingWorker(python, worker_path, env_extra=env_extra, log_cb=log_cb)
            self._key = key
            await self.worker.start()
        else:
            self.worker.log_cb = log_cb
        self._busy += 1
        return self.worker

    async def restart(self, python: str, worker_path: str, env_extra: dict[str, str], log_cb: LogCb) -> DoclingWorker:
        """Заменить упавший воркер новым (счётчик занятости не меняется)."""
        if self.worker is not None:
            await self.worker.shutdown()
        self.worker = DoclingWorker(python, worker_path, env_extra=env_extra, log_cb=log_cb)
        await self.worker.start()
        return self.worker

    def release(self, keep_warm_s: float) -> None:
        self._busy = max(0, self._busy - 1)
        if self._busy == 0 and self.worker is not None:
            if keep_warm_s <= 0:
                asyncio.get_running_loop().create_task(self.close())
            else:
                self._idle_task = asyncio.get_running_loop().create_task(self._idle_close(keep_warm_s))

    async def _idle_close(self, seconds: float) -> None:
        try:
            await asyncio.sleep(seconds)
            if self._busy == 0:
                await self.close()
        except asyncio.CancelledError:
            pass

    async def close(self) -> None:
        if self._idle_task:
            self._idle_task.cancel()
            self._idle_task = None
        if self.worker is not None:
            w, self.worker = self.worker, None
            await w.shutdown()

    @property
    def state(self) -> str:
        if self.worker is None or not self.worker.alive:
            return "stopped"
        return "busy" if self._busy else "warm"
