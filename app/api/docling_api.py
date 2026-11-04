"""API раздела «Docling»: проверка установки, список файлов, запуск конвертации, документы и качество, привязка исходников."""
from __future__ import annotations

import asyncio
import os
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from ..docling import docs as docs_mod
from ..docling import naming, options, quality, rules, scan
from ..docling.worker_manager import WorkerError
from ..ollama.client import OllamaError
from .deps import err, svc

router = APIRouter(prefix="/docling")


def _worker_err(exc: WorkerError):
    status = {"python_missing": 409, "spawn_failed": 502, "timeout": 504}.get(exc.code, 502)
    raise err(status, exc.code, str(exc), traceback=exc.traceback[-1500:])


@router.get("/status")
async def status(request: Request):
    return await asyncio.to_thread(svc(request).docling.status)      # автопоиск интерпретатора не должен блокировать сервер


@router.get("/options")
async def get_options(request: Request):
    s = svc(request)
    return {"defs": [d.to_dict() for d in options.OPTION_DEFS], "values": s.settings.get("docling.options"),
            "defaults": options.DEFAULTS, "availability": options.availability(s.docling.capabilities),
            "capabilities": s.docling.capabilities, "output_formats": list(options.OUTPUT_FORMATS)}


@router.post("/check")
async def run_check(request: Request):
    s = svc(request)
    try:
        return await s.docling.run_check()
    except WorkerError as exc:
        _worker_err(exc)


@router.post("/trial")
async def run_trial(request: Request):
    try:
        return await svc(request).docling.run_trial()
    except WorkerError as exc:
        _worker_err(exc)


class ScanBody(BaseModel):
    path: str
    recursive: bool = True
    template: str | None = None


@router.post("/scan")
async def scan_source(request: Request, body: ScanBody):
    s = svc(request)
    opts = s.settings.get("docling.options")
    template = body.template or opts["name_template"]
    if naming.validate_template(template):
        raise err(422, "bad_template", template)
    exts = scan.extension_map((s.docling.capabilities or {}).get("formats"))
    res = await asyncio.to_thread(scan.scan, body.path, recursive=body.recursive, extensions=exts,
                                  output_dir=s.docling.output_dir(), template=template, store=s.docling.store)
    if res["error"] == "not_found":
        raise err(404, "fs_not_found", body.path)
    summary = scan.summarize(res["files"], skip_existing=bool(opts["skip_existing"]), pages_per_min=s.docling.pages_per_min())
    return {**res, "summary": summary, "formats": sorted(set(exts.values())), "output_dir": str(s.docling.output_dir())}


class SummaryBody(BaseModel):
    files: list[dict[str, Any]]


@router.post("/summary")
async def summary(request: Request, body: SummaryBody):
    s = svc(request)
    return scan.summarize(body.files, skip_existing=bool(s.settings.get("docling.options")["skip_existing"]),
                          pages_per_min=s.docling.pages_per_min())


class PreCheckBody(BaseModel):
    files: list[dict[str, Any]] = Field(default_factory=list)
    options: dict[str, Any] | None = None


@router.post("/warnings")
async def warnings(request: Request, body: PreCheckBody):
    """Предупреждения перед запуском конвертации (каталог п. 11 ТЗ)."""
    s = svc(request)
    try:
        opts = options.validate_options(body.options if body.options is not None else s.settings.get("docling.options"))
    except options.OptionError as exc:
        raise err(422, exc.code, str(exc), key=exc.key)
    py, src = await asyncio.to_thread(s.docling.python)
    try:
        loaded = [p["name"] for p in await s.ollama.ps()]
    except OllamaError:
        loaded = []
    out_dir = s.docling.output_dir()
    ctx = rules.ConvertContext(py, src, s.docling.capabilities, opts, None, s.docling.artifacts_path(),
                               bool(s.settings.get("docling.offline")), loaded, body.files, rules.free_disk(str(out_dir)))
    return {"warnings": rules.check_convert(ctx)}


class ConvertBody(BaseModel):
    items: list[dict[str, Any]]
    options: dict[str, Any] | None = None
    title: str | None = None


@router.post("/convert", status_code=201)
async def convert(request: Request, body: ConvertBody):
    s = svc(request)
    if not body.items:
        raise err(422, "no_files", "")
    try:
        opts = options.validate_options(body.options if body.options is not None else s.settings.get("docling.options"))
    except options.OptionError as exc:
        raise err(422, exc.code, str(exc), key=exc.key)
    items = [{"path": i["path"], "root": i.get("root"), "pages": i.get("pages")} for i in body.items]
    task = s.tasks.create("docling.convert", {"items": items, "options": opts, "output_dir": str(s.docling.output_dir())},
                          title=body.title)
    return {"task": task}


# --- документы и качество ---------------------------------------------------------------
@router.get("/docs")
async def list_docs(request: Request, q: str | None = None, limit: int = 500, offset: int = 0):
    s = svc(request)
    items = s.docling.store.list(limit, offset, q)
    for d in items:                               # статус исходника для списка документов
        d["src_exists"] = bool(d["src_path"]) and os.path.exists(d["src_path"])
        d["md_exists"] = os.path.exists(d["md_path"])
    return {"docs": items}


def _doc(request: Request, doc_id: int) -> dict[str, Any]:
    d = svc(request).docling.store.get(doc_id)
    if d is None:
        raise err(404, "doc_not_found", str(doc_id))
    return d


@router.get("/docs/{doc_id}")
async def get_doc(request: Request, doc_id: int):
    return {"doc": _doc(request, doc_id)}


@router.get("/docs/{doc_id}/page/{page}")
async def doc_page(request: Request, doc_id: int, page: int):
    d = _doc(request, doc_id)
    try:
        text = Path(d["md_path"]).read_text(encoding="utf-8")
    except OSError:
        raise err(404, "md_missing", d["md_path"])
    sections = quality.split_markdown_pages(text)
    return {"page": page, "text": sections.get(page, ""), "exists": page in sections, "src_path": d["src_path"]}


class PageOkBody(BaseModel):
    pages: list[int]
    ok: bool = True


@router.post("/docs/{doc_id}/page-ok")
async def page_ok(request: Request, doc_id: int, body: PageOkBody):
    """«Отметить как нормальную» (для действительно пустых страниц); запоминается и учитывается в светофоре."""
    s = svc(request)
    d = _doc(request, doc_id)
    pages = d["quality"].get("pages", [])
    chars = {x["page"]: x["chars"] for x in pages}
    garb = {x["page"]: x.get("garbage", 0.0) for x in pages}
    ok = {x["page"] for x in pages if x.get("ok")}
    ok = (ok | set(body.pages)) if body.ok else (ok - set(body.pages))
    rep = quality.analyze(chars, garb, min_chars=s.settings.get("quality.min_chars"),
                          median_ratio=s.settings.get("quality.median_ratio"), ok_pages=ok)
    s.docling.store.update_quality(doc_id, rep)
    return {"quality": rep}


class RedoBody(BaseModel):
    pages: list[int]


@router.post("/docs/{doc_id}/redo", status_code=201)
async def redo(request: Request, doc_id: int, body: RedoBody):
    s = svc(request)
    d = _doc(request, doc_id)
    caps = s.docling.capabilities
    if caps is not None and not caps.get("page_range"):
        raise err(409, "no_page_range", "эта версия Docling не поддерживает page_range")
    if not body.pages:
        raise err(422, "no_pages", "")
    if not d["src_path"] or not os.path.exists(d["src_path"]):
        raise err(409, "source_missing", str(d["src_path"]))
    return {"task": s.tasks.create("docling.redo_pages", {"doc_id": doc_id, "pages": body.pages},
                                   title="@task.docling.redo.title")}


@router.delete("/docs/{doc_id}")
async def forget_doc(request: Request, doc_id: int):
    """Удалить запись о документе (сам .md и исходник не трогаются)."""
    _doc(request, doc_id)
    svc(request).docling.store.delete(doc_id)
    return {"ok": True}


class BindBody(BaseModel):
    src_root: str
    md_dir: str | None = None


@router.post("/bind")
async def bind(request: Request, body: BindBody):
    s = svc(request)
    root = Path(body.src_root)
    if not root.is_dir():
        raise err(404, "fs_not_found", body.src_root)
    md_dir = Path(body.md_dir) if body.md_dir else s.docling.output_dir()
    if not md_dir.is_dir():
        raise err(404, "fs_not_found", str(md_dir))
    tmpl = s.settings.get("docling.options")["name_template"]
    return await asyncio.to_thread(docs_mod.bind_legacy, s.docling.store, md_dir, root, template=tmpl)
