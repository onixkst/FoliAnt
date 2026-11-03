from __future__ import annotations

from fastapi import APIRouter, Request
from pydantic import BaseModel

from .. import fs
from ..config import RECENT_MAX
from .deps import err, svc

router = APIRouter(prefix="/fs")


class RecentBody(BaseModel):
    paths: list[str]
    kind: str = "folder"     # folder | file


def _wrap_fs(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except fs.FsError as exc:
        raise err(exc.status, exc.code, str(exc))


@router.get("/roots")
async def roots(request: Request):
    s = svc(request)
    recent = fs.get_recent(s.db, RECENT_MAX) if s.settings.get("recents.enabled") else []
    return fs.roots(recent)


@router.get("/list")
async def list_dir(path: str, exts: str = "", dirs_only: bool = False, show_hidden: bool = False):
    ext_set = {e.strip().lower().lstrip(".") for e in exts.split(",") if e.strip()} or None
    return _wrap_fs(fs.list_dir, path, exts=ext_set, dirs_only=dirs_only, show_hidden=show_hidden)


@router.get("/stat")
async def stat(path: str):
    return _wrap_fs(fs.stat_path, path)


@router.post("/recent")
async def add_recent(request: Request, body: RecentBody):
    s = svc(request)
    if s.settings.get("recents.enabled"):
        fs.add_recent(s.db, body.paths, body.kind, RECENT_MAX)
    return {"recent": fs.get_recent(s.db, RECENT_MAX)}


@router.delete("/recent")
async def clear_recent(request: Request):
    fs.clear_recent(svc(request).db)
    return {"recent": []}
