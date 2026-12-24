"""История запусков, повтор с теми же настройками, очистка, экспорт результатов."""
from __future__ import annotations

import asyncio
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel

from .. import export as EX
from .. import platform_win
from ..core.settings import SettingError
from ..core.tasks import ACTIVE_STATES
from ..scan import rundiff
from .deps import err, svc

router = APIRouter()


def export_dir(s) -> Path:
    custom = str(s.settings.get("export.dir") or "").strip()
    d = Path(custom) if custom else s.cfg.data_dir / "exports"
    d.mkdir(parents=True, exist_ok=True)
    return d


# --- очистка -----------------------------------------------------------------------------------------------
class DeleteBody(BaseModel):
    ids: list[str] = []
    all: bool = False
    older_than_days: float | None = None
    state: str | None = None
    kind: str | None = None


@router.post("/history/delete")
async def history_delete(request: Request, body: DeleteBody):
    """Выборочная (`ids`) или массовая (`all`, `older_than_days`, фильтры) очистка. Идущие задачи не удаляются; индекс и .md — тоже."""
    s = svc(request)
    ids = list(body.ids)
    if body.all or body.older_than_days is not None:
        since_cut = time.time() - body.older_than_days * 86400 if body.older_than_days is not None else None
        sql, args = "SELECT id FROM tasks WHERE 1=1", []
        if body.state:
            sql += " AND state=?"
            args.append(body.state)
        if body.kind:
            sql += " AND (kind=? OR kind LIKE ?)"
            args += [body.kind, f"{body.kind}.%"]
        if since_cut is not None:
            sql += " AND created<?"
            args.append(since_cut)
        ids += [r["id"] for r in s.db.query(sql, tuple(args))]
    elif not ids:
        raise err(422, "nothing_selected", "Не выбраны запуски")
    res = await asyncio.to_thread(s.tasks.delete, list(dict.fromkeys(ids)))
    s.bus.publish("history.changed", {"deleted": res["deleted"]})
    return res


# --- повтор -----------------------------------------------------------------------------------------------
def reopen_plan(task: dict[str, Any]) -> tuple[str, dict[str, Any], dict[str, Any]]:
    """(страница, настройки для применения, данные для формы) по параметрам прошлого запуска."""
    p, kind = task["params"], task["kind"]
    values: dict[str, Any] = {}
    form: dict[str, Any] = {}
    if kind.startswith("search.") or kind == "index.build":
        if p.get("targets"):
            values["search.targets"] = p["targets"]
        for src, key in (("scan", "scan.options"), ("rag", "rag.options"), ("params", "model.params"), ("llm", "models.llm"),
                         ("llm_final", "models.llm_final"), ("embed_model", "models.embed")):
            if p.get(src) not in (None, ""):
                values[key] = p[src]
        if p.get("llm_b"):
            values["models.llm_b"] = p["llm_b"]
        if p.get("compare") is not None and kind == "search.compare":
            values["compare.options"] = p["compare"]
        mode = p.get("mode") or ("rag" if p.get("embed") else "words")
        if mode in ("scan", "rag", "hybrid", "words"):
            values["search.mode"] = mode
        form = {"question": p.get("question", ""), "compare": kind == "search.compare"}
        return "search", values, form
    if kind.startswith("docling."):
        if p.get("options"):
            values["docling.options"] = p["options"]
        items = p.get("items") or []
        form = {"files": len(items)}
        return "docling", values, form
    return "history", values, form


@router.post("/history/{task_id}/reopen")
async def history_reopen(request: Request, task_id: str):
    """Подставить настройки и вопрос прошлого запуска в соответствующий раздел. Некорректные значения пропускаются и перечисляются."""
    s = svc(request)
    try:
        task = s.tasks.get(task_id)
    except Exception:
        raise err(404, "task_not_found", task_id)
    page, values, form = reopen_plan(task)
    applied, skipped = [], []
    for k, v in values.items():
        try:
            s.settings.set_many({k: v})
            applied.append(k)
        except SettingError as exc:
            skipped.append({"key": k, "reason": exc.code})
    return {"page": page, "applied": applied, "skipped": skipped, "form": form, "task_id": task_id, "state": task["state"],
            "resumable": bool(task.get("resumable")) and task["state"] == "interrupted"}


# --- экспорт -------------------------------------------------------------------------------------------------
class ExportBody(BaseModel):
    format: str = "md"


@router.post("/export/{task_id}")
async def export_result(request: Request, task_id: str, body: ExportBody):
    s = svc(request)
    if body.format not in ("md", "xlsx"):
        raise err(422, "bad_format", body.format)
    try:
        t = s.tasks.get(task_id)
    except Exception:
        raise err(404, "task_not_found", task_id)
    if t["state"] in ACTIVE_STATES:
        raise err(409, "bad_state", "Задача ещё выполняется")
    d = export_dir(s)
    name = EX.file_name(s.db, task_id, body.format)
    path = d / name
    lang = str(s.settings.get("ui.language") or "ru")
    try:
        if body.format == "md":
            text = await asyncio.to_thread(EX.markdown, s.db, task_id)
            await asyncio.to_thread(path.write_text, text, "utf-8")
        else:
            await asyncio.to_thread(EX.xlsx, s.db, task_id, path, lang)
    except OSError as exc:
        raise err(500, "write_failed", str(exc))
    return {"path": str(path), "name": name, "size": path.stat().st_size, "dir": str(d)}


class ExportManyBody(BaseModel):
    ids: list[str] = []
    all: bool = False


@router.post("/history/export")
async def history_export(request: Request, body: ExportManyBody):
    """Один `.xlsx` по выбранным запускам (`ids`) либо по всем завершённым запускам поиска (`all`)."""
    s = svc(request)
    if body.all:
        ids = [r["id"] for r in s.db.query("SELECT id FROM tasks WHERE kind LIKE 'search.%' AND state IN ('done','interrupted') ORDER BY created")]
    else:
        ids = list(dict.fromkeys(body.ids))
    ids = [i for i in ids if s.db.query_one("SELECT 1 AS x FROM tasks WHERE id=? AND state NOT IN ('queued','running','paused','cancelling')", (i,))]
    if not ids:
        raise err(422, "nothing_selected", "Нет завершённых запусков для экспорта")
    name = f"{time.strftime('%Y%m%d-%H%M%S')}_history.xlsx"
    path = export_dir(s) / name
    lang = str(s.settings.get("ui.language") or "ru")
    try:
        await asyncio.to_thread(EX.xlsx_many, s.db, ids, path, lang)
    except OSError as exc:
        raise err(500, "write_failed", str(exc))
    return {"path": str(path), "name": name, "size": path.stat().st_size, "dir": str(export_dir(s)), "runs": len(ids)}


@router.get("/history/compare")
async def history_compare(request: Request, a: str, b: str):
    """Сопоставление находок и итогов двух запусков поиска (повторов одного вопроса, разных моделей или режимов)."""
    s = svc(request)
    for tid in (a, b):
        row = s.db.query_one("SELECT kind, state FROM tasks WHERE id=?", (tid,))
        if row is None:
            raise err(404, "task_not_found", tid)
        if not row["kind"].startswith("search.") or row["kind"] == "search.compare":
            raise err(422, "not_comparable", tid)
        if row["state"] in ACTIVE_STATES:
            raise err(409, "bad_state", tid)
    return await asyncio.to_thread(rundiff.diff_runs, s.db, a, b)


@router.get("/export/{task_id}/markdown")
async def export_markdown(request: Request, task_id: str):
    """Markdown результата для буфера обмена."""
    s = svc(request)
    try:
        text = await asyncio.to_thread(EX.markdown, s.db, task_id)
    except KeyError:
        raise err(404, "task_not_found", task_id)
    return {"text": text}


_SAFE = re.compile(r"^[^\\/:*?\"<>|\x00-\x1f]+$")


@router.get("/export/file/{name}")
async def export_download(request: Request, name: str):
    """Скачать ранее экспортированный файл (только из папки экспорта)."""
    d = export_dir(svc(request))
    if not _SAFE.match(name) or name in (".", "..") or Path(name).suffix.lower() not in (".md", ".xlsx"):
        raise err(404, "no_file", name)
    path = d / name
    if not path.is_file():
        raise err(404, "no_file", name)
    return FileResponse(path, filename=name)


class FolderBody(BaseModel):
    path: str


@router.post("/system/open-folder")
async def open_folder(request: Request, body: FolderBody):
    """Показать папку в проводнике — только папки данных программы (экспорт, профили, данные)."""
    s = svc(request)
    target = Path(body.path)
    allowed = [s.cfg.data_dir.resolve(), export_dir(s).resolve()]
    try:
        res = target.resolve()
    except OSError:
        raise err(404, "no_folder", body.path)
    folder = res if res.is_dir() else res.parent
    if not any(folder == a or a in folder.parents for a in allowed) or not folder.is_dir():
        raise err(403, "folder_not_allowed", "Можно открывать только папки данных программы")
    opened = False
    try:
        if platform_win.is_windows():
            os.startfile(str(folder))  # type: ignore[attr-defined]  # noqa: S606
            opened = True
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(folder)])
            opened = True
        else:
            subprocess.Popen(["xdg-open", str(folder)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            opened = True
    except (OSError, AttributeError):
        pass
    return {"opened": opened, "path": str(folder)}
