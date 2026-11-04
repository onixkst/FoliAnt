"""API индекса для RAG, гибрида и ключевого поиска: состояние, построение, очистка (п. 8.3 ТЗ)."""
from __future__ import annotations

import asyncio

from fastapi import APIRouter, Request

from ..rag import indexer
from ..rag.store import IndexStore
from ..scan import engine
from .deps import err, svc
from .search_api import MODES, ScanBody, _index_part, _resolve

router = APIRouter()


@router.post("/index/status")
async def index_status_api(request: Request, body: ScanBody):
    s = svc(request)
    mode = body.mode if body.mode in MODES and body.mode != "scan" else "rag"
    r = _resolve(s, body)
    files = await asyncio.to_thread(engine.expand_targets, body.targets, r["scan"]["glob"], r["scan"]["recursive"])
    status, warnings = await _index_part(s, files, r, mode)
    return {"index": status, "warnings": warnings, "overall": IndexStore(s.db).summary()}


@router.post("/index/build", status_code=201)
async def index_build(request: Request, body: ScanBody):
    """Построить/обновить индекс области поиска. Эмбеддинги — для RAG и гибрида; «точным словам» они не нужны."""
    s = svc(request)
    r = _resolve(s, body)
    files = await asyncio.to_thread(engine.expand_targets, body.targets, r["scan"]["glob"], r["scan"]["recursive"])
    if not files:
        raise err(422, "no_files", "По выбранным путям и маске файлов не найдено")
    embed = body.mode in ("rag", "hybrid") or body.mode == "all"
    if embed and not r["embed_model"]:
        raise err(422, "no_embed_model", "Не выбрана эмбеддинг-модель")
    params = {"targets": body.targets, "glob": r["scan"]["glob"], "recursive": r["scan"]["recursive"], "rag": r["rag"],
              "embed": embed, "embed_model": r["embed_model"] if embed else ""}
    task = s.tasks.create(indexer.KIND, params, None)
    return {"task": task}


@router.post("/index/clear")
async def index_clear(request: Request, body: dict):
    """Удалить индекс выбранных документов (`targets`) либо весь (`all: true`). Файлы пользователя не трогаются."""
    s = svc(request)
    store = IndexStore(s.db)
    if body.get("all"):
        n = await asyncio.to_thread(store.delete, None)
    else:
        files = await asyncio.to_thread(engine.expand_targets, body.get("targets") or [], body.get("glob") or "*.md", True)
        n = await asyncio.to_thread(store.delete, [str(f) for f in files])
    return {"deleted": n, "overall": store.summary()}
