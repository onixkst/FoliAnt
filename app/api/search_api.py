"""API раздела «Поиск» (полный скан, RAG, гибрид, сравнение) и источников для просмотрщика PDF."""
from __future__ import annotations

import asyncio
import os
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel

from .. import platform_win
from ..core.settings import SettingError
from ..core.tasks import ACTIVE_STATES, TaskError
from ..docling import docs as docs_mod
from ..docling import quality
from ..ollama import params as P
from ..ollama.client import OllamaError
from ..core.warnings import make
from ..rag import options as RO, search_tasks as rag_tasks
from ..rag.hybrid import select_spans
from ..rag.status import index_status, index_warnings
from ..rag.store import IndexStore
from ..scan import compare as CMP, engine, options as SO, windows as W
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
    embed_model: str | None = None
    rag: dict[str, Any] | None = None
    llm_b: str | None = None
    compare: dict[str, Any] | None = None
    batch: str | None = None          # запуск входит в набор шаблонов: настройки пользователя при этом не перезаписываются


MODES = ("scan", "rag", "hybrid", "words")
KINDS = {engine.KIND, rag_tasks.RAG_KIND, rag_tasks.WORDS_KIND, CMP.KIND}


def _kind_for(mode: str) -> str:
    return {"scan": engine.KIND, "hybrid": engine.KIND, "rag": rag_tasks.RAG_KIND, "words": rag_tasks.WORDS_KIND}[mode]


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
    try:
        rag = RO.validate(body.rag if body.rag is not None else s.settings.get("rag.options"))
    except RO.RagOptionError as exc:
        raise err(422, exc.code, str(exc), key=exc.key)
    embed = body.embed_model if body.embed_model is not None else s.settings.get("models.embed")
    try:
        cmp_opts = CMP.validate(body.compare if body.compare is not None else s.settings.get("compare.options"))
    except CMP.CompareOptionError as exc:
        raise err(422, exc.code, str(exc), key=exc.key)
    llm_b = body.llm_b if body.llm_b is not None else s.settings.get("models.llm_b")
    return {"params": params, "scan": so, "llm": llm or "", "llm_final": llm_final or "", "rag": rag, "embed_model": embed or "",
            "compare": cmp_opts, "llm_b": llm_b or ""}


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
            "rag": {**RO.spec(), "values": s.settings.get("rag.options")}, "embed_model": s.settings.get("models.embed"),
            "compare": {**CMP.spec(), "values": s.settings.get("compare.options"), "llm_b": s.settings.get("models.llm_b")},
            "mode": s.settings.get("search.mode"), "views": list(SO.VIEWS)}


def _mode_needs(mode: str, rag: dict[str, Any]) -> tuple[bool, bool]:
    """(нужна ли LLM, нужны ли эмбеддинги)."""
    return (mode in ("scan", "hybrid") or (mode == "rag" and not rag["no_llm"]), mode in ("rag", "hybrid"))


async def _index_part(s, files: list[Path], r: dict[str, Any], mode: str):
    want_emb = mode in ("rag", "hybrid")
    model = r["embed_model"] or None
    if model and not s.ollama.catalog.models:
        try:
            await s.ollama.models(refresh=True)           # нужен контекст эмбеддинг-модели для проверки длины чанка
        except OllamaError:
            pass
    st = await asyncio.to_thread(index_status, s.db, files, r["rag"], model, want_emb and bool(model))
    info = s.ollama.catalog.get(model) if model else None
    return st, index_warnings(st, model, info.context_length if info else None)


async def _compare_part(request: Request, s, body: ScanBody, r: dict[str, Any], mode: str, plan: dict[str, Any]):
    """Сводка сравнения двух моделей: размер выборки, оценка времени «A + B», предупреждения модели B."""
    so, opt = r["scan"], r["compare"]
    reasons: list[str] = []
    if mode not in ("scan", "hybrid"):
        reasons.append("compare_mode")
    sides = CMP.build_sides(r["llm"], r["llm_b"], opt)
    if not r["llm_b"]:
        reasons.append("no_model_b")
    elif any(not x["llm"] for x in sides[2:]):
        reasons.append("no_model_extra")
    elif CMP.duplicate_sides(sides):
        reasons.append("same_model")
    n_all = plan["windows"]
    n = n_all if opt["sample_mode"] == "all" else min(opt["n"], n_all) if mode == "scan" else opt["n"]
    st = ScanStore(s.db)
    rates = [st.recent_rate(x["llm"], int({**r["params"], **x["params"]}["num_ctx"]), so["parallel"]) if x["llm"] else None for x in sides]
    ests = [n * rate / so["parallel"] if rate else None for rate in rates]
    warnings: list[dict] = []
    seen = {r["llm"]}
    for x in sides[1:]:
        if x["llm"] and (x["llm"] not in seen or x["params"]):
            seen.add(x["llm"])
            chk = await check_warnings(request, CheckBody(
                mode="scan", llm=x["llm"], llm_final=x["llm"], params={**r["params"], **x["params"]},
                window={"size": so["window_size"], "unit": so["window_unit"], "overlap": so["overlap"]}, parallel=so["parallel"]))
            warnings += [{**w, "params": {**(w.get("params") or {}), "side": x["label"]}} for w in chk["warnings"] if w["code"] != "OLLAMA_DOWN"]
    return ({"n": n, "n_all": n_all, "rate_a": rates[0], "rate_b": rates[1], "est_a": ests[0], "est_b": ests[1],
             "ests": {x["label"]: e for x, e in zip(sides, ests)}, "sides": len(sides),
             "est_seconds": sum(ests) if all(ests) else None, "sample_mode": opt["sample_mode"]},
            warnings, reasons)


@router.post("/search/plan")
async def search_plan(request: Request, body: ScanBody):
    """Сводка перед запуском: число файлов и окон, оценка времени, предупреждения, состояние индекса."""
    s = svc(request)
    mode = body.mode if body.mode in MODES else "scan"
    r = _resolve(s, body)
    so = r["scan"]
    plan = await asyncio.to_thread(_plan_files, body.targets, so)
    files = await asyncio.to_thread(engine.expand_targets, body.targets, so["glob"], so["recursive"])
    needs_llm, needs_emb = _mode_needs(mode, r["rag"])
    warnings: list[dict] = []
    estimate = None
    if mode != "words":
        check_mode = {"scan": "scan", "hybrid": "hybrid", "rag": "rag" if needs_llm else "rag_only"}[mode]
        check = await check_warnings(request, CheckBody(
            mode=check_mode, llm=r["llm"], llm_final=r["llm_final"], embed=r["embed_model"], params=r["params"],
            window={"size": so["window_size"], "unit": so["window_unit"], "overlap": so["overlap"]} if mode in ("scan", "hybrid") else None,
            parallel=so["parallel"]))
        warnings, estimate = check["warnings"], check["estimate"]
    index = None
    if mode != "scan":
        index, iw = await _index_part(s, files, r, mode)
        warnings = warnings + iw
    est_seconds = None
    rate = ScanStore(s.db).recent_rate(r["llm"], int(r["params"]["num_ctx"]), so["parallel"]) if (r["llm"] and mode == "scan") else None
    if rate and plan["windows"]:
        est_seconds = plan["windows"] * rate / so["parallel"]
    if plan["no_markers"] and mode in ("scan", "hybrid"):
        warnings.append(make("NO_PAGE_MARKERS", n=len(plan["no_markers"]), names=", ".join(plan["no_markers"][:5])))
    blocked = any(w["level"] == "error" for w in warnings) or plan["files"] == 0 or not body.question.strip()
    reasons = []
    if plan["files"] == 0:
        reasons.append("no_files")
    if not body.question.strip():
        reasons.append("no_question")
    if any(w["level"] == "error" for w in warnings):
        reasons.append("warnings")
    cmp_info = None
    if body.compare is not None:
        cmp_info, cw, creasons = await _compare_part(request, s, body, r, mode, plan)
        warnings = warnings + cw
        reasons += creasons
        blocked = blocked or bool(creasons) or any(w["level"] == "error" for w in cw)
        if any(w["level"] == "error" for w in cw) and "warnings" not in reasons:
            reasons.append("warnings")
        est_seconds = cmp_info["est_seconds"]
    return {**plan, "mode": mode, "est_seconds": est_seconds, "rate_source": "history" if rate else None, "sec_per_window": rate,
            "warnings": warnings, "estimate": estimate, "blocked": blocked, "reasons": reasons, "index": index, "compare": cmp_info}


@router.post("/search/preview")
async def search_preview(request: Request, body: ScanBody):
    """Гибрид: какие окна отберёт индекс (вызывает эмбеддинг-модель один раз для вопроса)."""
    s = svc(request)
    r = _resolve(s, body)
    so = r["scan"]
    if not body.question.strip() or not r["embed_model"]:
        raise err(422, "no_question" if not body.question.strip() else "no_embed_model", "")
    files = await asyncio.to_thread(engine.expand_targets, body.targets, so["glob"], so["recursive"])
    store = IndexStore(s.db)
    ready = [str(f) for f in files if (d := store.doc(str(f))) and d["emb_model"] == r["embed_model"] and not store.null_embeddings(d["id"])]
    if not ready:
        raise err(409, "index_missing", "Индекс не построен")
    cpt = W.CHARS_PER_TOKEN_DEFAULT
    win = W.window_chars(so["window_size"], so["window_unit"], cpt)
    ov = max(0, min(int(so["overlap"] * cpt) if so["window_unit"] == "tokens" else int(so["overlap"]), win - 1))
    try:
        sel = await select_spans(s.ollama, store, question=body.question, md_paths=ready, embed_model=r["embed_model"], rag=r["rag"],
                                 win_chars=win, overlap_chars=ov, llm=r["llm"], params=r["params"])
    except OllamaError as exc:
        raise err(502, exc.code, str(exc))
    if r["rag"]["unload_after"]:
        try:
            await s.ollama.client.unload(r["embed_model"])
        except OllamaError:
            pass
    return {"selected": sel.selected, "possible": sel.possible, "savings_pct": sel.savings_pct, "capped": sel.capped,
            "docs": len(sel.spans), "chunks": len(sel.hits), "indexed_docs": len(ready), "total_docs": len(files)}


def hybrid_recall_report(findings: list[dict[str, Any]], windows: dict[tuple[int, int], dict[str, Any]], docs: dict[int, dict[str, Any]],
                         spans: dict[str, list[tuple[int, int, float]]]) -> dict[str, Any]:
    """Какие окна с находками полного скана попали бы в отбор гибрида (центр окна внутри выбранного места)."""
    seen: set[tuple[int, int]] = set()
    missed: list[dict[str, Any]] = []
    covered = 0
    for f in findings:
        key = (f["doc_idx"], f["idx"])
        w, d = windows.get(key), docs.get(f["doc_idx"])
        if key in seen or w is None or d is None:
            continue
        seen.add(key)
        centre = (w["start"] + w["end"]) // 2
        if any(a <= centre < b for a, b, _ in spans.get(d["md_path"], [])):
            covered += 1
        else:
            missed.append({"doc": f["doc"], "md_path": f["md_path"], "where": f["where"], "text": f["text"][:300]})
    total = len(seen)
    return {"found_windows": total, "covered": covered, "missed": missed, "recall_pct": round(100 * covered / total) if total else None}


@router.post("/search/{task_id}/hybrid-recall")
async def hybrid_recall(request: Request, task_id: str):
    """Сравнение режимов: сколько окон с находками полного скана гибрид пропустил бы по текущему индексу (эмбеддинги нужны)."""
    s = svc(request)
    t = _task_row(s, task_id)
    if t["kind"] != engine.KIND or (t["params"].get("mode") or "scan") != "scan":
        raise err(422, "not_a_scan", task_id)
    if t["state"] in ACTIVE_STATES:
        raise err(409, "bad_state", "Задача ещё выполняется")
    p = t["params"]
    r = _resolve(s, ScanBody(question=p.get("question", ""), targets=p.get("targets") or [], scan=p.get("scan"), rag=p.get("rag"),
                             embed_model=p.get("embed_model") or None))
    if not r["embed_model"]:
        raise err(422, "no_embed_model", "Не выбрана эмбеддинг-модель")
    st, store = ScanStore(s.db), IndexStore(s.db)
    docs = {d["doc_idx"]: d for d in st.docs(task_id)}
    ready = [d["md_path"] for d in docs.values() if (row := store.doc(d["md_path"])) and row["emb_model"] == r["embed_model"] and not store.null_embeddings(row["id"])]
    if not ready:
        raise err(409, "index_missing", "Индекс не построен")
    win = max((d["win_chars"] for d in docs.values()), default=0) or 1
    so = r["scan"]
    ov = max(0, min(int(so["overlap"] * (W.CHARS_PER_TOKEN_DEFAULT if so["window_unit"] == "tokens" else 1)), win - 1))
    try:
        sel = await select_spans(s.ollama, store, question=p.get("question", ""), md_paths=ready, embed_model=r["embed_model"], rag=r["rag"],
                                 win_chars=win, overlap_chars=ov, llm=r["llm"], params=r["params"])
    except OllamaError as exc:
        raise err(502, exc.code, str(exc))
    if r["rag"]["unload_after"]:
        try:
            await s.ollama.client.unload(r["embed_model"])
        except OllamaError:
            pass
    wins = {(w["doc_idx"], w["idx"]): w for w in st.windows(task_id) if w["sub"] == 0}
    rep = hybrid_recall_report(st.findings(task_id), wins, docs, sel.spans)
    return {**rep, "selected": sel.selected, "possible": sel.possible, "savings_pct": sel.savings_pct, "indexed_docs": len(ready), "total_docs": len(docs)}


@router.post("/search/scan", status_code=201)
async def search_scan(request: Request, body: ScanBody):
    s = svc(request)
    q = body.question.strip()
    if not q:
        raise err(422, "no_question", "Вопрос пуст")
    if len(q) > 20000:
        raise err(422, "question_too_long", "Вопрос слишком длинный")
    if body.mode not in MODES:
        raise err(422, "bad_mode", body.mode)
    mode = body.mode
    r = _resolve(s, body)
    needs_llm, needs_emb = _mode_needs(mode, r["rag"])
    if needs_llm and not r["llm"]:
        raise err(422, "no_model", "Не выбрана модель")
    files = await asyncio.to_thread(engine.expand_targets, body.targets, r["scan"]["glob"], r["scan"]["recursive"])
    if not files:
        raise err(422, "no_files", "По выбранным путям и маске файлов не найдено")
    plan = await asyncio.to_thread(_plan_files, body.targets, r["scan"])
    blocking: list[dict] = []
    if mode != "words":
        check = await check_warnings(request, CheckBody(
            mode={"scan": "scan", "hybrid": "hybrid", "rag": "rag" if needs_llm else "rag_only"}[mode], llm=r["llm"], llm_final=r["llm_final"],
            embed=r["embed_model"], params=r["params"],
            window={"size": r["scan"]["window_size"], "unit": r["scan"]["window_unit"], "overlap": r["scan"]["overlap"]} if mode in ("scan", "hybrid") else None,
            parallel=r["scan"]["parallel"]))
        blocking = [w for w in check["warnings"] if w["level"] == "error"]
    if mode != "scan":
        _, iw = await _index_part(s, files, r, mode)
        blocking += [w for w in iw if w["level"] == "error"]
    if blocking:
        raise err(409, "blocked", "Запуск заблокирован предупреждениями уровня «ошибка»", warnings=blocking)
    params = {"question": q, "targets": body.targets, "mode": mode, "llm": r["llm"], "llm_final": r["llm_final"],
              "params": r["params"], "scan": r["scan"], "rag": r["rag"], "embed_model": r["embed_model"],
              "plan": {k: plan[k] for k in ("files", "windows", "chars")}}
    if body.batch:
        params["batch"] = body.batch
    else:
        try:
            s.settings.set_many({"search.targets": body.targets, "scan.options": r["scan"], "rag.options": r["rag"], "search.mode": mode})
        except SettingError:
            pass
    title = q.lstrip("@") or q                      # «@ключ» в заголовке задачи означает ключ i18n
    title = title if len(title) <= TITLE_LEN else title[:TITLE_LEN - 1] + "…"
    task = s.tasks.create(_kind_for(mode), params, title)
    return {"task": task}


@router.post("/search/{task_id}/expand", status_code=201)
async def search_expand(request: Request, task_id: str):
    """«Расширить до полного скана»: тот же вопрос, документы и параметры, но все окна (а не только отобранные)."""
    s = svc(request)
    t = _task_row(s, task_id)
    if t["state"] in ACTIVE_STATES:
        raise err(409, "bad_state", "Задача ещё выполняется")
    params = {k: v for k, v in t["params"].items() if k not in ("retry", "only_keys")}
    params["mode"] = "scan"
    if not params.get("llm"):
        params["llm"] = s.settings.get("models.llm") or ""
        if not params["llm"]:
            raise err(422, "no_model", "Не выбрана модель")
    task = s.tasks.create(engine.KIND, params, t["title"], parent_id=None)
    return {"task": task}


def _task_row(s, tid: str) -> dict[str, Any]:
    try:
        t = s.tasks.get(tid)
    except TaskError:
        raise err(404, "task_not_found", tid)
    except KeyError:
        raise err(404, "task_not_found", tid)
    if t["kind"] not in KINDS:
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


class QuoteOkBody(BaseModel):
    ok: bool = True


@router.post("/search/findings/{finding_id}/quote-ok")
async def finding_quote_ok(request: Request, finding_id: int, body: QuoteOkBody):
    """Отметка «цитата верна» у находки с ✖ (или её снятие): нужна для статистики ложных срабатываний проверки цитат."""
    s = svc(request)
    f = await asyncio.to_thread(ScanStore(s.db).set_user_ok, finding_id, body.ok)
    if f is None:
        raise err(404, "finding_not_found", str(finding_id))
    return {"finding": f}


@router.get("/search/quote-stats")
async def quote_stats(request: Request):
    """Статистика по моделям: доля ✖, которые пользователь счёл ложными (подсказка для порога `citations_threshold`)."""
    return {"models": await asyncio.to_thread(ScanStore(svc(request).db).quote_stats)}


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


@router.post("/viewer/open/{doc_id}")
async def viewer_open_source(request: Request, doc_id: int):
    """Открыть исходный файл документа программой по умолчанию. Только файлы, записанные в `docs` (произвольные пути не принимаются)."""
    s = svc(request)
    d = docs_mod.DocStore(s.db).get(doc_id)
    sp = d.get("src_path") if d else None
    if not sp or not os.path.isfile(sp):
        raise err(404, "source_missing", sp or "")
    if not await asyncio.to_thread(platform_win.open_in_system, Path(sp)):
        raise err(500, "open_failed", sp)
    return {"ok": True, "path": sp}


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


# --- сравнение двух моделей -------------------------------------------------------------------
@router.post("/search/compare", status_code=201)
async def search_compare(request: Request, body: ScanBody):
    s = svc(request)
    q = body.question.strip()
    if not q:
        raise err(422, "no_question", "Вопрос пуст")
    mode = body.mode if body.mode in ("scan", "hybrid") else None
    if mode is None:
        raise err(422, "compare_mode", "Сравнение доступно для режимов «Полный скан» и «Гибрид»")
    r = _resolve(s, body)
    if not r["llm"] or not r["llm_b"]:
        raise err(422, "no_model", "Выберите модели A и B")
    sides = CMP.build_sides(r["llm"], r["llm_b"], r["compare"])
    if any(not x["llm"] for x in sides):
        raise err(422, "no_model", "Выберите модели для всех сторон сравнения")
    if CMP.duplicate_sides(sides):
        raise err(422, "same_model", "Две стороны сравнения совпадают: измените модель или параметры")
    files = await asyncio.to_thread(engine.expand_targets, body.targets, r["scan"]["glob"], r["scan"]["recursive"])
    if not files:
        raise err(422, "no_files", "По выбранным путям и маске файлов не найдено")
    blocking: list[dict] = []
    for x in sides:
        model = x["llm"]
        check = await check_warnings(request, CheckBody(
            mode="hybrid" if mode == "hybrid" else "scan", llm=model, llm_final=model, embed=r["embed_model"], params={**r["params"], **x["params"]},
            window={"size": r["scan"]["window_size"], "unit": r["scan"]["window_unit"], "overlap": r["scan"]["overlap"]},
            parallel=r["scan"]["parallel"]))
        blocking += [w for w in check["warnings"] if w["level"] == "error"]
    if mode == "hybrid":
        _, iw = await _index_part(s, files, r, "hybrid")
        blocking += [w for w in iw if w["level"] == "error"]
    if blocking:
        raise err(409, "blocked", "Запуск заблокирован предупреждениями уровня «ошибка»", warnings=blocking)
    params = {"question": q, "targets": body.targets, "mode": mode, "llm": r["llm"], "llm_b": r["llm_b"], "llm_final": "",
              "params": r["params"], "scan": r["scan"], "rag": r["rag"], "embed_model": r["embed_model"], "compare": r["compare"]}
    try:
        s.settings.set_many({"search.targets": body.targets, "scan.options": r["scan"], "compare.options": r["compare"], "models.llm_b": r["llm_b"]})
    except SettingError:
        pass
    title = (q.lstrip("@") or q)
    title = title if len(title) <= TITLE_LEN else title[:TITLE_LEN - 1] + "…"
    return {"task": s.tasks.create(CMP.KIND, params, title)}


def _compare_task(s, tid: str) -> dict[str, Any]:
    t = _task_row(s, tid)
    if t["kind"] != CMP.KIND:
        raise err(404, "not_a_comparison", tid)
    return t


@router.get("/search/{task_id}/compare")
async def compare_report(request: Request, task_id: str):
    s = svc(request)
    t = _compare_task(s, task_id)
    rep = await asyncio.to_thread(CMP.build_report, s.db, task_id)
    return {"task": t, "question": t["params"].get("question", ""), **rep}


class UseBody(BaseModel):
    side: str


@router.post("/search/{task_id}/compare/use")
async def compare_use(request: Request, task_id: str, body: UseBody):
    s = svc(request)
    t = _compare_task(s, task_id)
    if t["state"] in ACTIVE_STATES:
        raise err(409, "bad_state", "Сравнение ещё выполняется")
    if body.side not in [x["label"] for x in CMP._sides_of(s.db, task_id)]:
        raise err(422, "bad_side", body.side)
    try:
        return await asyncio.to_thread(CMP.use_side, s.db, task_id, body.side)
    except KeyError:
        raise err(409, "no_result", "У этой стороны нет результата")


@router.get("/search/{task_id}/compare/export")
async def compare_export(request: Request, task_id: str):
    s = svc(request)
    t = _compare_task(s, task_id)
    text = await asyncio.to_thread(CMP.export_markdown, s.db, task_id, t["params"].get("question", ""))
    return {"filename": "compare_result.md", "text": text}
