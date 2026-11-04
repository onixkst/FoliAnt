"""Общий движок задач (п. 3–4 ТЗ).

Любой длительный процесс — задача: `async def runner(ctx: TaskContext)`.
Движок даёт очередь («одна тяжёлая за раз»), паузу на границе шага, отмену,
контрольные точки в SQLite, прогресс/ETA, журнал и события для UI.
"""
from __future__ import annotations

import asyncio
import time
import traceback
import uuid
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..config import (LOG_RING, PROGRESS_MIN_INTERVAL_S, STREAM_MIN_INTERVAL_S,
                      STREAM_TAIL_CHARS, TICK_S)
from .db import Database, dumps, loads
from .eta import EtaEstimator
from .events import EventBus
from .settings import SettingsStore

QUEUED, RUNNING, PAUSED, CANCELLING = "queued", "running", "paused", "cancelling"
DONE, FAILED, CANCELED, INTERRUPTED = "done", "failed", "canceled", "interrupted"
ACTIVE_STATES = frozenset({QUEUED, RUNNING, PAUSED, CANCELLING})
FINAL_STATES = frozenset({DONE, FAILED, CANCELED, INTERRUPTED})
LOG_LEVELS = ("info", "warn", "error")

Runner = Callable[["TaskContext"], Awaitable[None]]


class TaskError(Exception):
    """Ошибка управления задачей (неверное состояние, неизвестный вид)."""

    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code


class TaskInterrupted(Exception):
    """Задача не может идти дальше по внешней причине (например, остановилась Ollama), но её можно продолжить:
    состояние `interrupted`, контрольные точки сохранены (кнопка «Продолжить»)."""

    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code


@dataclass(frozen=True)
class TaskKind:
    kind: str
    runner: Runner
    default_title: str = "@task.untitled"   # строка вида «@ключ» = ключ i18n
    heavy: bool = True                      # тяжёлые идут по одной
    resumable: bool = True                  # можно продолжить после прерывания
    supports_retry_failed: bool = False     # понимает params["only_keys"]
    retry_params: Callable[[dict], dict] | None = None   # как получить параметры «Повторить» (полный перезапуск) из параметров запуска


@dataclass
class Runtime:
    """Состояние активной задачи в памяти."""

    id: str
    kind: TaskKind
    title: str
    params: dict
    state: str
    created: float
    eta: EtaEstimator
    parent_id: str | None = None
    started: float | None = None
    finished: float | None = None
    error: str | None = None
    resume: bool = False
    pause_requested: bool = False
    cancel_requested: bool = False
    shutting_down: bool = False
    queue_reason: dict | None = None
    # прогресс
    unit: str = "items"
    units_done: float = 0.0
    units_total: float | None = None
    label: str | None = None
    # визуализация
    stages: list[dict] = field(default_factory=list)
    active_stage: dict | None = None
    counters: dict[str, float] = field(default_factory=dict)
    warnings: list[dict] = field(default_factory=list)
    errors: list[dict] = field(default_factory=list)
    metrics: dict[str, Any] = field(default_factory=dict)
    current: str = ""
    # служебное
    step_idx: int = 0
    log_ring: deque = field(default_factory=lambda: deque(maxlen=LOG_RING))
    stream_buf: str = ""
    last_progress_emit: float = 0.0
    last_stream_emit: float = 0.0
    progress_dirty: bool = False
    resume_event: asyncio.Event = field(default_factory=asyncio.Event)
    task: asyncio.Task | None = None

    def progress_dict(self) -> dict:
        return {"done": self.units_done, "total": self.units_total, "unit": self.unit, "label": self.label}

    def view(self) -> dict:
        return {
            "id": self.id, "kind": self.kind.kind, "title": self.title, "params": self.params,
            "state": self.state, "pausing": self.pause_requested and self.state == RUNNING,
            "created": self.created, "started": self.started, "finished": self.finished,
            "error": self.error, "parent_id": self.parent_id,
            "progress": self.progress_dict(), "eta": self.eta.snapshot().to_dict(),
            "counters": self.counters, "stages": self.stages, "active_stage": self.active_stage,
            "warnings": self.warnings, "errors": self.errors, "metrics": self.metrics,
            "current": self.current, "queue_reason": self.queue_reason,
            "heavy": self.kind.heavy, "resumable": self.kind.resumable,
            "supports_retry_failed": self.kind.supports_retry_failed,
        }


class TaskContext:
    """Интерфейс задачи к движку. Синхронные методы можно звать из любого потока."""

    def __init__(self, manager: "TaskManager", rt: Runtime):
        self._m = manager
        self._rt = rt

    # --- сведения ---------------------------------------------------------
    @property
    def task_id(self) -> str:
        return self._rt.id

    @property
    def params(self) -> dict:
        return self._rt.params

    @property
    def parent_id(self) -> str | None:
        return self._rt.parent_id

    @property
    def resume(self) -> bool:
        """True, если задача продолжается после прерывания."""
        return self._rt.resume

    @property
    def cancel_requested(self) -> bool:
        return self._rt.cancel_requested

    def setting(self, key: str) -> Any:
        return self._m.settings.get(key)

    # --- управление ходом -------------------------------------------------
    async def checkpoint(self) -> None:
        """Граница шага: здесь срабатывают пауза и отмена."""
        rt = self._rt
        if rt.cancel_requested:
            raise asyncio.CancelledError()
        if rt.pause_requested:
            self._m._enter_pause(rt)
            await rt.resume_event.wait()
            if rt.cancel_requested:
                raise asyncio.CancelledError()

    # --- прогресс ---------------------------------------------------------
    def set_total(self, units: float | None, weight: float | None = None, unit: str | None = None) -> None:
        rt = self._rt
        rt.units_total = units
        rt.eta.set_total(weight if weight is not None else units)
        if unit:
            rt.unit = unit
        self._m._emit_progress(rt, force=True)

    def advance(self, units: float = 1, weight: float | None = None, label: str | None = None,
                seconds: float | None = None) -> None:
        """Шаг выполнен: учесть в прогрессе, ETA и истории шагов."""
        rt = self._rt
        w = float(units if weight is None else weight)
        rt.units_done += units
        if label is not None:
            rt.label = label
        sec = rt.eta.step(w, seconds)
        self._m._record_step(rt, label, units, w, sec)
        self._m._emit_progress(rt)

    def skip(self, units: float = 1, weight: float | None = None) -> None:
        """Шаг пропущен/уже выполнен ранее: прогресс растёт, скорость не меняется."""
        rt = self._rt
        rt.units_done += units
        rt.eta.add_done(units if weight is None else weight)
        self._m._emit_progress(rt)

    def set_label(self, label: str | None) -> None:
        self._rt.label = label
        self._m._emit_progress(self._rt)

    # --- визуализация -----------------------------------------------------
    def set_stages(self, stages: list[tuple[str, str]]) -> None:
        """Цепочка этапов для режима «с анимацией»: [(key, ключ_i18n), …]."""
        self._rt.stages = [{"key": k, "label_key": lk} for k, lk in stages]
        self._m.bus.publish("task.stages", {"id": self._rt.id, "stages": self._rt.stages})

    def stage(self, key: str, **params: Any) -> None:
        self._rt.active_stage = {"key": key, "params": params}
        self._m.bus.publish("task.stage", {"id": self._rt.id, "active_stage": self._rt.active_stage})

    def counter(self, name: str, delta: float = 1, *, set_to: float | None = None) -> None:
        rt = self._rt
        rt.counters[name] = set_to if set_to is not None else rt.counters.get(name, 0) + delta
        self._m._emit_progress(rt)

    def set_current(self, text: str) -> None:
        self._rt.current = text[:2000]
        self._m.bus.publish("task.current", {"id": self._rt.id, "text": self._rt.current})

    def stream(self, delta: str) -> None:
        """Поток ответа модели (в БД не пишется; в UI — последние STREAM_TAIL_CHARS)."""
        self._m._emit_stream(self._rt, delta)

    def stream_reset(self) -> None:
        self._rt.stream_buf = ""
        self._m.bus.publish("task.stream", {"id": self._rt.id, "reset": True, "delta": ""})

    def metrics(self, **kv: Any) -> None:
        self._rt.metrics.update(kv)
        self._m.bus.publish("task.metrics", {"id": self._rt.id, "metrics": kv})

    # --- журнал и результаты ---------------------------------------------
    def log(self, level: str, message: str) -> None:
        self._m._log(self._rt, level if level in LOG_LEVELS else "info", message)

    def warn(self, code: str, level: str = "warn", **params: Any) -> None:
        """Предупреждение из каталога п. 11 (тексты — в i18n `warn.<CODE>.*`)."""
        w = {"code": code, "level": level, "params": params, "ts": time.time()}
        self._rt.warnings.append(w)
        self._m.bus.publish("task.warning", {"id": self._rt.id, "warning": w})
        self._m._log(self._rt, "warn" if level != "error" else "error", f"[{code}] {params}" if params else f"[{code}]")

    def item(self, item: dict) -> None:
        """Результат шага (находка и т. п.) — только событие, хранение решает вид задачи."""
        self._m.bus.publish("task.item", {"id": self._rt.id, "item": item})

    def error_item(self, key: str, label: str, message: str) -> None:
        """Ошибка шага: фиксируется в списке ошибок, задача продолжается."""
        e = {"key": key, "label": label, "message": message}
        self._rt.errors.append(e)
        self._m.bus.publish("task.error_item", {"id": self._rt.id, "error": e})
        self._m._log(self._rt, "error", f"{label}: {message}")

    # --- контрольные точки -----------------------------------------------
    def save_checkpoint(self, key: str, value: Any = True) -> None:
        self._m.db.execute(
            "INSERT INTO task_checkpoints(task_id, key, value_json) VALUES(?,?,?) "
            "ON CONFLICT(task_id, key) DO UPDATE SET value_json=excluded.value_json",
            (self._rt.id, key, dumps(value)),
        )

    def checkpoints(self, prefix: str = "") -> dict[str, Any]:
        rows = self._m.db.query(
            "SELECT key, value_json FROM task_checkpoints WHERE task_id=? AND key LIKE ?",
            (self._rt.id, prefix.replace("%", r"\%") + "%"),
        )
        return {r["key"]: loads(r["value_json"]) for r in rows}


class TaskManager:
    def __init__(self, db: Database, bus: EventBus, settings: SettingsStore, logs_dir: Path | None = None):
        self.db = db
        self.bus = bus
        self.settings = settings
        self.logs_dir = logs_dir
        self._kinds: dict[str, TaskKind] = {}
        self._rt: dict[str, Runtime] = {}
        self._queue: list[str] = []
        self._ticker: asyncio.Task | None = None
        self._stopping = False

    # --- регистрация и запуск --------------------------------------------
    def register(self, kind: TaskKind) -> None:
        self._kinds[kind.kind] = kind

    def kinds(self) -> list[dict]:
        return [{"kind": k.kind, "heavy": k.heavy, "resumable": k.resumable,
                 "supports_retry_failed": k.supports_retry_failed} for k in self._kinds.values()]

    async def start(self) -> None:
        self.bus.bind_loop(asyncio.get_running_loop())
        self._stopping = False
        now = time.time()
        # задачи, не дожившие до завершения прошлого запуска, → interrupted
        self.db.execute(
            "UPDATE tasks SET state=?, finished=COALESCE(finished, ?), error=COALESCE(error, 'code:app_closed') "
            "WHERE state IN (?,?,?,?)",
            (INTERRUPTED, now, QUEUED, RUNNING, PAUSED, CANCELLING),
        )
        self._ticker = asyncio.create_task(self._tick_loop(), name="task-ticker")

    async def stop(self) -> None:
        """Завершение приложения: идущие задачи → interrupted (их можно продолжить)."""
        self._stopping = True
        if self._ticker:
            self._ticker.cancel()
        running = [rt for rt in self._rt.values() if rt.task and not rt.task.done()]
        for rt in running:
            rt.shutting_down = True
            rt.resume_event.set()
            rt.task.cancel()
        if running:
            await asyncio.gather(*(rt.task for rt in running), return_exceptions=True)
        for tid in list(self._queue):
            rt = self._rt.get(tid)
            if rt:
                self._finalize_state(rt, INTERRUPTED, error="code:app_closed")
        self._queue.clear()

    # --- создание ---------------------------------------------------------
    def create(self, kind: str, params: dict | None = None, title: str | None = None,
               parent_id: str | None = None, *, resume: bool = False) -> dict:
        k = self._kinds.get(kind)
        if k is None:
            raise TaskError("unknown_kind", kind)
        params = dict(params or {})
        tid = uuid.uuid4().hex[:12]
        now = time.time()
        title = title or k.default_title
        self.db.execute(
            "INSERT INTO tasks(id, kind, title, params_json, state, created, parent_id) VALUES(?,?,?,?,?,?,?)",
            (tid, kind, title, dumps(params), QUEUED, now, parent_id),
        )
        rt = self._new_runtime(tid, k, title, params, QUEUED, now, parent_id, resume)
        self._queue.append(tid)
        self.bus.publish("task.created", {"task": rt.view()})
        self._pump()
        return self.get(tid)

    def _new_runtime(self, tid: str, k: TaskKind, title: str, params: dict, state: str, created: float,
                     parent_id: str | None, resume: bool) -> Runtime:
        window = int(self.settings.get("tasks.eta_window"))
        rt = Runtime(id=tid, kind=k, title=title, params=params, state=state, created=created,
                     eta=EtaEstimator(window=window), parent_id=parent_id, resume=resume)
        self._rt[tid] = rt
        return rt

    # --- очередь ----------------------------------------------------------
    def _active_heavy(self) -> Runtime | None:
        for rt in self._rt.values():
            if rt.kind.heavy and rt.task and not rt.task.done():
                return rt
        return None

    def _pump(self) -> None:
        if self._stopping:
            return
        for tid in list(self._queue):
            rt = self._rt.get(tid)
            if rt is None:
                self._queue.remove(tid)
                continue
            if rt.kind.heavy:
                busy = self._active_heavy()
                if busy is not None:
                    pos = self._queue.index(tid) + 1
                    reason = {"code": "busy", "task_id": busy.id, "title": busy.title, "position": pos}
                    if rt.queue_reason != reason:
                        rt.queue_reason = reason
                        self.bus.publish("task.state", {"task": rt.view()})
                    continue
            self._queue.remove(tid)
            rt.queue_reason = None
            rt.started = rt.started or time.time()
            rt.resume_event.clear()
            rt.eta.start()
            self._set_state(rt, RUNNING)   # синхронно: отмена до первого шага уже видит RUNNING
            rt.task = asyncio.get_running_loop().create_task(self._run(rt), name=f"task-{tid}")
            rt.task.add_done_callback(lambda _t, r=rt: self._on_done(r))

    def _on_done(self, rt: Runtime) -> None:
        """Страховка: задача, отменённая до первого шага, тоже должна получить финальное состояние."""
        if rt.state not in FINAL_STATES:
            if rt.shutting_down or self._stopping:
                self._finalize_state(rt, INTERRUPTED, error="code:app_closed")
            else:
                self._finalize_state(rt, CANCELED if rt.cancel_requested else FAILED)
            self._pump()

    async def _run(self, rt: Runtime) -> None:
        ctx = TaskContext(self, rt)
        final, error = DONE, None
        try:
            await rt.kind.runner(ctx)
            if rt.cancel_requested:
                final = CANCELED
        except TaskInterrupted as exc:
            final, error = INTERRUPTED, f"code:{exc.code}"
            self._log(rt, "error", f"interrupted: {exc}")
        except asyncio.CancelledError:
            if rt.shutting_down or self._stopping:
                final, error = INTERRUPTED, "code:app_closed"
            elif rt.cancel_requested:
                final = CANCELED
            else:
                final, error = INTERRUPTED, "code:cancelled_externally"
        except Exception as exc:  # noqa: BLE001 — задача не должна ронять сервер
            final, error = FAILED, f"{type(exc).__name__}: {exc}"
            self._log(rt, "error", traceback.format_exc())
        finally:
            self._finalize_state(rt, final, error=error)
            self._pump()

    # --- состояния --------------------------------------------------------
    def _persist(self, rt: Runtime) -> None:
        summary = {
            "progress": rt.progress_dict(), "counters": rt.counters, "warnings": rt.warnings,
            "errors": rt.errors, "metrics": rt.metrics, "eta": rt.eta.snapshot().to_dict(),
        }
        duration = rt.eta.elapsed() if rt.started else None
        self.db.execute(
            "UPDATE tasks SET state=?, started=?, finished=?, duration_s=?, summary_json=?, error=? WHERE id=?",
            (rt.state, rt.started, rt.finished, duration, dumps(summary), rt.error, rt.id),
        )

    def _set_state(self, rt: Runtime, state: str, error: str | None = None) -> None:
        rt.state = state
        if error is not None:
            rt.error = error
        self._persist(rt)
        self.bus.publish("task.state", {"task": rt.view()})

    def _finalize_state(self, rt: Runtime, state: str, error: str | None = None) -> None:
        if rt.state in FINAL_STATES:
            return
        rt.pause_requested = False
        rt.finished = time.time()
        if rt.started:
            rt.eta.finish()
        self._flush_progress(rt, force=True)
        self._flush_stream(rt)
        self._set_state(rt, state, error)
        self._rt.pop(rt.id, None)  # дальше задачу отдаёт БД
        if rt.id in self._queue:
            self._queue.remove(rt.id)

    def _enter_pause(self, rt: Runtime) -> None:
        rt.resume_event.clear()
        rt.eta.pause()
        self._set_state(rt, PAUSED)

    # --- команды ----------------------------------------------------------
    def pause(self, tid: str) -> dict:
        rt = self._need_active(tid)
        if rt.state != RUNNING:
            raise TaskError("bad_state", f"pause from {rt.state}")
        rt.pause_requested = True
        self.bus.publish("task.state", {"task": rt.view()})  # pausing=True
        return rt.view()

    def resume(self, tid: str) -> dict:
        rt = self._need_active(tid)
        if rt.state == PAUSED:
            rt.pause_requested = False
            rt.eta.resume()
            self._set_state(rt, RUNNING)
            rt.resume_event.set()
        elif rt.state == RUNNING and rt.pause_requested:
            rt.pause_requested = False   # пауза запрошена, но шаг ещё не закончился
            self.bus.publish("task.state", {"task": rt.view()})
        else:
            raise TaskError("bad_state", f"resume from {rt.state}")
        return rt.view()

    def cancel(self, tid: str) -> dict:
        rt = self._need_active(tid)
        if rt.state == QUEUED:
            self._queue = [x for x in self._queue if x != tid]
            self._finalize_state(rt, CANCELED)
            self._pump()
            return self.get(tid)
        if rt.state == CANCELLING:
            return rt.view()
        rt.cancel_requested = True
        rt.pause_requested = False
        self._set_state(rt, CANCELLING)
        rt.eta.resume()   # время отмены считается активным
        rt.resume_event.set()
        if rt.task and not rt.task.done():
            rt.task.cancel()
        return rt.view()

    def retry(self, tid: str) -> dict:
        row = self._row(tid)
        if row["state"] in ACTIVE_STATES:
            raise TaskError("bad_state", "task is still active")
        k = self._kinds.get(row["kind"])
        params = loads(row["params_json"], {})
        if k is not None and k.retry_params is not None:
            params = k.retry_params(params)
        return self.create(row["kind"], params, row["title"], parent_id=tid)

    def retry_failed(self, tid: str) -> dict:
        row = self._row(tid)
        k = self._kinds.get(row["kind"])
        if k is None or not k.supports_retry_failed:
            raise TaskError("not_supported", "retry_failed")
        summary = loads(row["summary_json"], {})
        keys = [e["key"] for e in summary.get("errors", [])]
        if not keys:
            raise TaskError("no_errors", "nothing to retry")
        params = loads(row["params_json"], {})
        params["only_keys"] = keys
        return self.create(row["kind"], params, row["title"], parent_id=tid)

    def continue_task(self, tid: str) -> dict:
        """Продолжить прерванную задачу с контрольных точек (та же запись, тот же id)."""
        row = self._row(tid)
        k = self._kinds.get(row["kind"])
        if row["state"] != INTERRUPTED:
            raise TaskError("bad_state", f"continue from {row['state']}")
        if k is None or not k.resumable:
            raise TaskError("not_supported", "continue")
        if tid in self._rt:
            raise TaskError("bad_state", "already active")
        params = loads(row["params_json"], {})
        rt = self._new_runtime(tid, k, row["title"], params, QUEUED, row["created"], row["parent_id"], True)
        rt.started = row["started"]
        prev = loads(row["summary_json"], {})
        rt.counters = prev.get("counters", {})
        rt.warnings = prev.get("warnings", [])
        rt.error = None     # ошибки шагов не переносим: незавершённые шаги выполнятся заново
        rt.eta = EtaEstimator(window=rt.eta.window, carry=float(row["duration_s"] or 0.0))
        last = self.db.query_one("SELECT MAX(idx) AS m FROM task_steps WHERE task_id=?", (tid,))
        rt.step_idx = int((last or {}).get("m") or 0)
        prog = prev.get("progress") or {}
        rt.unit = prog.get("unit") or rt.unit
        self.db.execute("UPDATE tasks SET state=?, finished=NULL, error=NULL WHERE id=?", (QUEUED, tid))
        self._queue.append(tid)
        self.bus.publish("task.state", {"task": rt.view()})
        self._pump()
        return self.get(tid)

    # --- чтение -----------------------------------------------------------
    def _need_active(self, tid: str) -> Runtime:
        rt = self._rt.get(tid)
        if rt is None:
            self._row(tid)  # 404, если задачи нет вообще
            raise TaskError("bad_state", "task is not active")
        return rt

    def _row(self, tid: str) -> dict:
        row = self.db.query_one("SELECT * FROM tasks WHERE id=?", (tid,))
        if row is None:
            raise TaskError("not_found", tid)
        return row

    def get(self, tid: str) -> dict:
        rt = self._rt.get(tid)
        if rt is not None:
            return rt.view()
        return self._view_from_row(self._row(tid))

    def _view_from_row(self, row: dict) -> dict:
        summary = loads(row["summary_json"], {})
        k = self._kinds.get(row["kind"])
        eta = summary.get("eta") or {}
        duration = row["duration_s"]
        if duration is not None:
            eta = {**eta, "elapsed": duration}
        return {
            "id": row["id"], "kind": row["kind"], "title": row["title"], "params": loads(row["params_json"], {}),
            "state": row["state"], "pausing": False, "created": row["created"], "started": row["started"],
            "finished": row["finished"], "error": row["error"], "parent_id": row["parent_id"],
            "progress": summary.get("progress") or {"done": 0, "total": None, "unit": "items", "label": None},
            "eta": eta, "counters": summary.get("counters", {}), "stages": [], "active_stage": None,
            "warnings": summary.get("warnings", []), "errors": summary.get("errors", []),
            "metrics": summary.get("metrics", {}), "current": "", "queue_reason": None,
            "heavy": k.heavy if k else True, "resumable": bool(k and k.resumable),
            "supports_retry_failed": bool(k and k.supports_retry_failed),
        }

    def list(self, *, state: str | None = None, q: str | None = None, limit: int = 50,
             offset: int = 0, kind: str | None = None, since: float | None = None) -> list[dict]:
        sql, args = "SELECT * FROM tasks WHERE 1=1", []
        if state:
            sql += " AND state=?"
            args.append(state)
        if kind:                                    # `search` — все поиски (search.scan, search.rag, …), точное имя — один вид
            sql += " AND (kind=? OR kind LIKE ?)"
            args += [kind, f"{kind}.%"]
        if since is not None:
            sql += " AND created>=?"
            args.append(since)
        if q:
            sql += " AND (title LIKE ? OR kind LIKE ? OR params_json LIKE ?)"
            args += [f"%{q}%", f"%{q}%", f"%{q}%"]
        sql += " ORDER BY created DESC LIMIT ? OFFSET ?"
        args += [limit, offset]
        out = []
        for row in self.db.query(sql, tuple(args)):
            rt = self._rt.get(row["id"])
            out.append(rt.view() if rt else self._view_from_row(row))
        return out

    def delete(self, tids: list[str]) -> dict[str, list[str]]:
        """Удалить запуски из истории вместе с результатами и журналами. Идущие (в очереди, работающие, на паузе) не трогаем.
        Индекс и конвертированные файлы не затрагиваются."""
        deleted: list[str] = []
        skipped: list[str] = []
        for tid in tids:
            row = self.db.query_one("SELECT state FROM tasks WHERE id=?", (tid,))
            if row is None:
                continue
            if row["state"] in ACTIVE_STATES or tid in self._rt:
                skipped.append(tid)
                continue
            with self.db.transaction() as conn:
                for table in ("task_log", "task_checkpoints", "task_steps"):
                    conn.execute(f"DELETE FROM {table} WHERE task_id=?", (tid,))
                for table in ("scan_docs", "scan_windows", "findings", "scan_results"):    # результаты поиска (и прогонов A/B сравнения `<id>:A`)
                    conn.execute(f"DELETE FROM {table} WHERE task_id=? OR task_id LIKE ?", (tid, f"{tid}:%"))
                conn.execute("DELETE FROM tasks WHERE id=?", (tid,))
            if self.logs_dir is not None:
                try:
                    (self.logs_dir / f"{tid}.log").unlink(missing_ok=True)
                except OSError:
                    pass
            deleted.append(tid)
        return {"deleted": deleted, "skipped": skipped}

    def snapshot(self, recent: int = 30) -> list[dict]:
        views = {v["id"]: v for v in self.list(limit=recent)}
        for rt in self._rt.values():
            views[rt.id] = rt.view()
        return sorted(views.values(), key=lambda v: v["created"], reverse=True)

    def log_tail(self, tid: str, *, after_id: int = 0, limit: int = 500, level: str | None = None) -> list[dict]:
        sql = "SELECT id, ts, level, message FROM task_log WHERE task_id=? AND id>?"
        args: list[Any] = [tid, after_id]
        if level:
            sql += " AND level=?"
            args.append(level)
        sql += " ORDER BY id DESC LIMIT ?"
        args.append(limit)
        return list(reversed(self.db.query(sql, tuple(args))))

    def steps(self, tid: str) -> list[dict]:
        return self.db.query("SELECT idx, label, units, weight, seconds FROM task_steps WHERE task_id=? ORDER BY idx",
                             (tid,))

    # --- внутренняя механика событий ---------------------------------------
    def _log(self, rt: Runtime, level: str, message: str) -> None:
        ts = time.time()
        cur = self.db.execute("INSERT INTO task_log(task_id, ts, level, message) VALUES(?,?,?,?)",
                              (rt.id, ts, level, message))
        entry = {"id": cur.lastrowid, "ts": ts, "level": level, "message": message}
        rt.log_ring.append(entry)
        self.bus.publish("task.log", {"id": rt.id, "entry": entry})
        if self.logs_dir is not None:
            try:
                self.logs_dir.mkdir(parents=True, exist_ok=True)
                with (self.logs_dir / f"{rt.id}.log").open("a", encoding="utf-8") as fh:
                    stamp = time.strftime("%H:%M:%S", time.localtime(ts))
                    fh.write(f"{stamp} [{level}] {message}\n")
            except OSError:
                pass

    def _record_step(self, rt: Runtime, label: str | None, units: float, weight: float, seconds: float) -> None:
        rt.step_idx += 1
        try:
            self.db.execute(
                "INSERT OR REPLACE INTO task_steps(task_id, idx, label, units, weight, seconds) VALUES(?,?,?,?,?,?)",
                (rt.id, rt.step_idx, label, units, weight, seconds),
            )
        except Exception:  # история шагов не должна ронять задачу
            pass

    def _emit_progress(self, rt: Runtime, force: bool = False) -> None:
        now = time.monotonic()
        if force or now - rt.last_progress_emit >= PROGRESS_MIN_INTERVAL_S:
            self._flush_progress(rt, force=True)
        else:
            rt.progress_dirty = True

    def _flush_progress(self, rt: Runtime, force: bool = False) -> None:
        if not (force or rt.progress_dirty):
            return
        rt.progress_dirty = False
        rt.last_progress_emit = time.monotonic()
        self.bus.publish("task.progress", {"id": rt.id, "progress": rt.progress_dict(),
                                          "eta": rt.eta.snapshot().to_dict(), "counters": rt.counters})

    def _emit_stream(self, rt: Runtime, delta: str) -> None:
        rt.stream_buf += delta
        now = time.monotonic()
        if now - rt.last_stream_emit >= STREAM_MIN_INTERVAL_S:
            self._flush_stream(rt)

    def _flush_stream(self, rt: Runtime) -> None:
        if rt.stream_buf:
            delta, rt.stream_buf = rt.stream_buf[-STREAM_TAIL_CHARS:], ""
            rt.last_stream_emit = time.monotonic()
            self.bus.publish("task.stream", {"id": rt.id, "delta": delta})

    async def _tick_loop(self) -> None:
        try:
            while True:
                await asyncio.sleep(TICK_S)
                for rt in list(self._rt.values()):
                    if rt.state in (RUNNING, PAUSED, CANCELLING):
                        self._flush_progress(rt)
                        self._flush_stream(rt)
                        self.bus.publish("task.eta", {"id": rt.id, "eta": rt.eta.snapshot().to_dict()})
        except asyncio.CancelledError:
            pass
