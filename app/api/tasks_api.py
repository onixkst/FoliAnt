from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, Field

from ..core.tasks import TaskError
from .deps import err, svc

router = APIRouter()
_STATUS = {"unknown_kind": 404, "not_found": 404, "bad_state": 409, "not_supported": 409, "no_errors": 409}


class TaskCreate(BaseModel):
    kind: str
    params: dict[str, Any] = Field(default_factory=dict)
    title: str | None = None


def _wrap(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except TaskError as exc:
        raise err(_STATUS.get(exc.code, 400), exc.code, str(exc))


@router.get("/task-kinds")
async def task_kinds(request: Request):
    return {"kinds": svc(request).tasks.kinds()}


@router.get("/tasks")
async def list_tasks(request: Request, state: str | None = None, q: str | None = None, kind: str | None = None,
                     since: float | None = None, limit: int = Query(50, ge=1, le=500), offset: int = Query(0, ge=0)):
    return {"tasks": svc(request).tasks.list(state=state, q=q, kind=kind, since=since, limit=limit, offset=offset)}


@router.post("/tasks", status_code=201)
async def create_task(request: Request, body: TaskCreate):
    return {"task": _wrap(svc(request).tasks.create, body.kind, body.params, body.title)}


@router.get("/tasks/{tid}")
async def get_task(request: Request, tid: str):
    return {"task": _wrap(svc(request).tasks.get, tid)}


@router.get("/tasks/{tid}/log")
async def get_log(request: Request, tid: str, after_id: int = 0, limit: int = Query(500, ge=1, le=5000),
                  level: str | None = None):
    m = svc(request).tasks
    _wrap(m.get, tid)
    return {"log": m.log_tail(tid, after_id=after_id, limit=limit, level=level)}


@router.get("/tasks/{tid}/steps")
async def get_steps(request: Request, tid: str):
    m = svc(request).tasks
    _wrap(m.get, tid)
    return {"steps": m.steps(tid)}


def _action(name: str):
    async def handler(request: Request, tid: str):
        m = svc(request).tasks
        fn = getattr(m, name)
        return {"task": _wrap(fn, tid)}
    return handler


for _path, _method in (("pause", "pause"), ("resume", "resume"), ("cancel", "cancel"), ("retry", "retry"),
                       ("retry-failed", "retry_failed"), ("continue", "continue_task")):
    router.add_api_route(f"/tasks/{{tid}}/{_path}", _action(_method), methods=["POST"])
