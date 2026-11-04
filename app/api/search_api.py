"""API раздела «Поиск» (этап M3: полный скан) и источников для просмотрщика PDF (п. 8–9 ТЗ)."""
from __future__ import annotations

import asyncio
import os
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel

from ..core.settings import SettingError
from ..core.tasks import ACTIVE_STATES, TaskError
from ..docling import docs as docs_mod
from ..docling import quality
from ..ollama import params as P
from ..scan import engine, options as SO, prompts as PR, windows as W
from ..scan.store import ScanStore
from .deps import err, svc
from .ollama_api import CheckBody, check_warnings

router = APIRouter()
TITLE_LEN = 90
_PLAN_CACHE: dict[tuple, tuple[int, int, bool]] = {}     # (путь, mtime, размер, win, overlap) → (окон, вес, нет маркеров)
_PLAN_CACHE_MAX = 50000


class ScanBody(BaseModel):
    question: str = ""
    targets: list[str] = []
    mode: str = "scan"
    llm: str | None = None
    llm_final: str | None = None
    params: dict[str, Any] | None = None
    scan: dict[str, Any] | None = None


def _resolve(s, body: ScanBody) -> dict[str, Any]:
    """Проверенные параметры запуска (значения по умолчанию берутся из настроек)."""
    try:
        params = P.validate_params(body.params if body.params is not None else s.settings.get("model.params"))
    except P.ParamError as exc:
        raise err(422, exc.code, str(exc), key=exc.key)
    try:
        so = SO.validate(body.scan if body.scan is not None else s.settings.get("scan.options"))
    except SO.ScanOptionError as exc:
        raise err(422, exc.code, str(exc), key=exc.key)
    llm = body.llm if body.llm is not None else s.settings.get("models.llm")
    llm_final = body.llm_final if body.llm_final is not None else s.settings.get("models.llm_final")
    return {"params": params, "scan": so, "llm": llm or "", "llm_final": llm_final or ""}


def _count_windows(path: str, win: int, ov: int) -> tuple[int, int, bool]:
    st = os.stat(path)
    key = (path, st.st_mtime_ns, st.st_size, win, ov)
    hit = _PLAN_CACHE.get(key)
    if hit is not None:
        return hit
    text, _ = engine.read_text(Path(path))
    wins = list(W.windows(text, win, ov))
    val = (len(wins), sum(e - s for s, e in wins), not W.PAGE_RE.search(text))
    if len(_PLAN_CACHE) >= _PLAN_CACHE_MAX:
        _PLAN_CACHE.clear()
    _PLAN_CACHE[key] = val
    return val


def _plan_files(targets: list[str], so: dict[str, Any]) -> dict[str, Any]:
    files = engine.expand_targets(targets, so["glob"], so["recursive"])
    cpt = W.CHARS_PER_TOKEN_DEFAULT
    win = W.window_chars(so["window_size"], so["window_unit"], cpt)
    ov = int(so["overlap"] * cpt) if so["window_unit"] == "tokens" else int(so["overlap"])
    ov = max(0, min(ov, win - 1))
    windows = chars = 0
    nomark: list[str] = []
    missing: list[str] = []
    for f in files:
        try:
            n, w, nm = _count_windows(str(f), win, ov)
        except OSError:
            missing.append(f.name)
            continue
        windows += n
        chars += int(w)
        if nm:
            nomark.append(f.name)
    return {"files": len(files) - len(missing), "windows": windows, "chars": chars, "no_markers": nomark, "unreadable": missing,
            "win_chars": win, "cpt_assumed": cpt, "approx": so["window_unit"] == "tokens"}


@router.get("/search/options")
async def search_options(request: Request):
    s = svc(request)
    return {**SO.spec(), "values": s.settings.get("scan.options"), "targets": s.settings.get("search.targets"),
            "mode": s.settings.get("search.mode"), "views": list(SO.VIEWS)}


@router.post("/search/plan")
async def search_plan(request: Request, body: ScanBody):
    """Сводка перед запуском (п. 8.1): число файлов и окон, оценка времени, предупреждения."""
    s = svc(request)
    r = _resolve(s, body)
    so = r["scan"]
    plan = await asyncio.to_thread(_plan_files, body.targets, so)
    warnings: list[dict] = []
    est = None
    check = await check_warnings(request, CheckBody(
        mode=body.mode if body.mode in ("scan", "rag", "hybrid") else "scan", llm=r["llm"], llm_final=r["llm_final"], params=r["params"],
        window={"size": so["window_size"], "unit": so["window_unit"], "overlap": so["overlap"]}, parallel=so["parallel"]))
    warnings = check["warnings"]
    est_seconds = None
    rate = ScanStore(s.db).recent_rate(r["llm"], int(r["params"]["num_ctx"]), so["parallel"]) if r["llm"] else None
    if rate and plan["windows"]:
        est_seconds = plan["windows"] * rate / so["parallel"]
    if plan["no_markers"]:
        from ..core.warnings import make
        warnings.append(make("NO_PAGE_MARKERS", n=len(plan["no_markers"]), names=", ".join(plan["no_markers"][:5])))
    if body.mode in ("rag", "hybrid"):
        pass
    blocked = any(w["level"] == "error" for w in warnings) or plan["files"] == 0 or not body.question.strip()
    reasons = []
    if plan["files"] == 0:
        reasons.append("no_files")
    if not body.question.strip():
        reasons.append("no_question")
    if any(w["level"] == "error" for w in warnings):
        reasons.append("warnings")
    return {**plan, "est_seconds": est_seconds, "rate_source": "history" if rate else None, "sec_per_window": rate,
            "warnings": warnings, "estimate": check["estimate"], "blocked": blocked, "reasons": reasons}


@router.post("/search/scan", status_code=201)
async def search_scan(request: Request, body: ScanBody):
    s = svc(request)
    q = body.question.strip()
    if not q:
        raise err(422, "no_question", "Вопрос пуст")
    if len(q) > 20000:
        raise err(422, "question_too_long", "Вопрос слишком длинный")
    if body.mode != "scan":
        raise err(409, "mode_unavailable", "Режимы RAG и «Гибрид» появятся в следующем этапе")
    r = _resolve(s, body)
    if not r["llm"]:
        raise err(422, "no_model", "Не выбрана модель")
    files = await asyncio.to_thread(engine.expand_targets, body.targets, r["scan"]["glob"], r["scan"]["recursive"])
    if not files:
        raise err(422, "no_files", "По выбранным путям и маске файлов не найдено")
    plan = await asyncio.to_thread(_plan_files, body.targets, r["scan"])
    check = await check_warnings(request, CheckBody(
        mode="scan", llm=r["llm"], llm_final=r["llm_final"], params=r["params"],
        window={"size": r["scan"]["window_size"], "unit": r["scan"]["window_unit"], "overlap": r["scan"]["overlap"]},
        parallel=r["scan"]["parallel"]))
    blocking = [w for w in check["warnings"] if w["level"] == "error"]
    if blocking:
        raise err(409, "blocked", "Запуск заблокирован предупреждениями уровня «ошибка»", warnings=blocking)
    params = {"question": q, "targets": body.targets, "mode": "scan", "llm": r["llm"], "llm_final": r["llm_final"],
              "params": r["params"], "scan": r["scan"], "plan": {k: plan[k] for k in ("files", "windows", "chars")}}
    try:
        s.settings.set_many({"search.targets": body.targets, "scan.options": r["scan"], "search.mode": "scan"})
    except SettingError:
        pass
    title = q.lstrip("@") or q                      # «@ключ» в заголовке задачи означает ключ i18n
    title = title if len(title) <= TITLE_LEN else title[:TITLE_LEN - 1] + "…"
    task = s.tasks.create(engine.KIND, params, title)
    return {"task": task}


def _task_row(s, tid: str) -> dict[str, Any]:
    try:
        t = s.tasks.get(tid)
    except TaskError:
        raise err(404, "task_not_found", tid)
    except KeyError:
        raise err(404, "task_not_found", tid)
    if t["kind"] != engine.KIND:
        raise err(404, "not_a_search", tid)
    return t


def _norm(p: str) -> str:
    return os.path.normcase(os.path.normpath(p))


def _find_doc(s, md_path: str) -> dict[str, Any] | None:
    """Документ по пути .md: точное совпадение, иначе сравнение нормализованных путей (регистр и разделители на Windows)."""
    store = docs_mod.DocStore(s.db)
    d = store.by_md(md_path)
    if d is not None:
        return d
    target = _norm(md_path)
    for row in s.db.query("SELECT md_path FROM docs"):
        if _norm(row["md_path"]) == target:
            return store.by_md(row["md_path"])
    return None


def _source_info(s, md_path: str) -> dict[str, Any]:
    d = _find_doc(s, md_path)
    info: dict[str, Any] = {"md_path": md_path, "md_exists": os.path.exists(md_path), "doc_id": None, "kind": "md",
                            "src_name": None, "pages": None}
    if d:
        info.update(doc_id=d["id"], pages=d["pages"])
        sp = d.get("src_path")
        if sp:
            info["src_name"] = Path(sp).name
            if sp.lower().endswith(".pdf") and os.path.exists(sp):
                info["kind"] = "pdf"
            else:
                info["kind"] = "other" if os.path.exists(sp) else "missing"
    return info


@router.get("/search/{task_id}/result")
async def search_result(request: Request, task_id: str):
    s = svc(request)
    t = _task_row(s, task_id)
    st = ScanStore(s.db)
    res = st.result(task_id)
    findings = await asyncio.to_thread(st.findings, task_id)
    wins = await asyncio.to_thread(st.windows, task_id)
    docs_out = []
    for d in st.docs(task_id):
        docs_out.append({"idx": d["doc_idx"], "name": d["name"], "md_path": d["md_path"], "windows": d["windows"],
                         "source": await asyncio.to_thread(_source_info, s, d["md_path"])})
    summary = {
        "windows_done": sum(1 for w in wins if w["status"] in ("ok", "none", "empty")),
        "truncated": [f"{w['doc_idx']}:{w['idx']}:{w['sub']}" for w in wins if w["truncated"] and w["status"] != "split"],
        "errors": [f"{w['doc_idx']}:{w['idx']}:{w['sub']}" for w in wins if w["status"] == "error"],
    }
    return {"task": t, "question": (res or {}).get("question") or t["params"].get("question", ""),
            "final_text": (res or {}).get("final_text", ""), "final": (res or {}).get("final", {}),
            "stat": (res or {}).get("stat", {}), "has_result": res is not None, "findings": findings, "docs": docs_out,
            "windows": summary, "params": t["params"]}


class RetryBody(BaseModel):
    kind: str = "errors"          # errors | truncated | final
    shrink: float = 0.5


@router.post("/search/{task_id}/retry", status_code=201)
async def search_retry(request: Request, task_id: str, body: RetryBody):
    """Повтор отдельных окон (ошибочных / усечённых с меньшим окном) или только итога — как новая задача с копией результатов."""
    s = svc(request)
    t = _task_row(s, task_id)
    if t["state"] in ACTIVE_STATES:
        raise err(409, "bad_state", "Задача ещё выполняется")
    st = ScanStore(s.db)
    if body.kind == "truncated":
        keys = [engine.join_key(*k) for k in st.windows_with(task_id, truncated=True)]
    elif body.kind == "errors":
        keys = [engine.join_key(*k) for k in st.windows_with(task_id, status="error")]
    elif body.kind == "final":
        keys = ["final"]
    else:
        raise err(422, "bad_kind", body.kind)
    if not keys:
        raise err(409, "nothing_to_retry", body.kind)
    if not 0.1 <= body.shrink <= 0.9:
        raise err(422, "bad_shrink", "shrink должен быть от 0.1 до 0.9")
    params = dict(t["params"])
    params.pop("only_keys", None)
    params["retry"] = {"kind": body.kind, "keys": keys, "shrink": body.shrink if body.kind == "truncated" else 0}
    try:
        task = s.tasks.create(engine.KIND, params, t["title"], parent_id=task_id)
    except TaskError as exc:
        raise err(409, exc.code, str(exc))
    return {"task": task}


# --- источники для просмотрщика ---------------------------------------------------------------
def _known_md(s, md: str) -> bool:
    if s.db.query_one("SELECT 1 AS x FROM docs WHERE md_path=?", (md,)):
        return True
    if s.db.query_one("SELECT 1 AS x FROM scan_docs WHERE md_path=? LIMIT 1", (md,)):
        return True
    target = _norm(md)
    return any(_norm(r["md_path"]) == target for r in s.db.query("SELECT md_path FROM docs UNION SELECT md_path FROM scan_docs"))


@router.get("/viewer/source")
async def viewer_source(request: Request, md: str):
    s = svc(request)
    if not _known_md(s, md):
        raise err(404, "unknown_document", md)
    return await asyncio.to_thread(_source_info, s, md)


@router.get("/viewer/pdf/{doc_id}")
async def viewer_pdf(request: Request, doc_id: int):
    """Исходный PDF документа; Range-запросы обслуживает FileResponse (нужно pdf.js для постраничной подгрузки)."""
    s = svc(request)
    d = docs_mod.DocStore(s.db).get(doc_id)
    sp = d.get("src_path") if d else None
    if not sp or not sp.lower().endswith(".pdf") or not os.path.isfile(sp):
        raise err(404, "source_missing", sp or "")
    return FileResponse(sp, media_type="application/pdf", filename=Path(sp).name, content_disposition_type="inline")


@router.get("/viewer/md")
async def viewer_md(request: Request, md: str, page: int | None = None, start: int | None = None, end: int | None = None):
    """Фрагмент Markdown (запасной просмотр без PDF): страница по маркерам либо диапазон страниц."""
    s = svc(request)
    if not _known_md(s, md):
        raise err(404, "unknown_document", md)
    try:
        text = await asyncio.to_thread(lambda: Path(md).read_text(encoding="utf-8-sig", errors="replace"))
    except OSError:
        raise err(404, "md_missing", md)
    sections = quality.split_markdown_pages(text)
    if not sections:
        return {"pages": [], "text": text[:30000], "paginated": False, "truncated": len(text) > 30000}
    lo = start if start is not None else page
    hi = end if end is not None else lo
    if lo is None:
        lo, hi = min(sections), min(sections)
    picked = {p: sections[p] for p in sorted(sections) if lo <= p <= (hi or lo)}
    return {"pages": [{"page": p, "text": t} for p, t in picked.items()], "paginated": True, "available": [min(sections), max(sections)],
            "truncated": False}
