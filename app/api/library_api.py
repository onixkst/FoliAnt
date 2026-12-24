"""Шаблоны вопросов, профили настроек, отчёт об окружении и лицензии."""
from __future__ import annotations

import asyncio
import time
import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from .. import diagnostics, hardware_profiles as HW, profiles as PF
from ..ollama import params as P
from ..rag import options as RO
from ..scan import options as SO
from ..core.settings import SettingError
from ..templates_store import TemplateStore
from .deps import err, svc
from .history_api import export_dir
from .search_api import ScanBody, search_scan

router = APIRouter()


# --- шаблоны вопросов -------------------------------------------------------------------------------------
class TemplateBody(BaseModel):
    name: str
    question: str
    settings: dict[str, Any] = {}
    prompts: dict[str, str] = {}


def _clean_template(body: TemplateBody) -> tuple[str, str, dict[str, Any], dict[str, str]]:
    name, question = body.name.strip(), body.question.strip()
    if not name:
        raise err(422, "no_name", "Нет названия")
    if not question:
        raise err(422, "no_question", "Нет вопроса")
    st = dict(body.settings or {})
    out: dict[str, Any] = {}
    try:
        if st.get("mode") in ("scan", "rag", "hybrid", "words"):
            out["mode"] = st["mode"]
        if st.get("scan") is not None:
            scan = SO.validate(st["scan"])
            scan.pop("prompts", None)                         # свои промпты хранятся отдельно
            out["scan"] = scan
        if st.get("rag") is not None:
            out["rag"] = RO.validate(st["rag"])
        if st.get("params") is not None:
            out["params"] = P.validate_params(st["params"])
    except (SO.ScanOptionError, RO.RagOptionError, P.ParamError) as exc:
        raise err(422, getattr(exc, "code", "bad_value"), str(exc), key=getattr(exc, "key", None))
    prompts = {k: v for k, v in (body.prompts or {}).items() if k in SO.PR.PROMPT_KEYS and isinstance(v, str) and v.strip()}
    return name[:120], question[:20000], out, prompts


@router.get("/templates")
async def templates_list(request: Request, q: str | None = None):
    return {"templates": TemplateStore(svc(request).db).list(q)}


@router.post("/templates", status_code=201)
async def templates_create(request: Request, body: TemplateBody):
    name, question, settings, prompts = _clean_template(body)
    return {"template": TemplateStore(svc(request).db).create(name, question, settings, prompts)}


@router.put("/templates/{tid}")
async def templates_update(request: Request, tid: int, body: TemplateBody):
    store = TemplateStore(svc(request).db)
    if store.get(tid) is None:
        raise err(404, "not_found", str(tid))
    name, question, settings, prompts = _clean_template(body)
    return {"template": store.update(tid, name, question, settings, prompts)}


@router.delete("/templates/{tid}")
async def templates_delete(request: Request, tid: int):
    store = TemplateStore(svc(request).db)
    t = store.get(tid)
    if t is None:
        raise err(404, "not_found", str(tid))
    if t["builtin"]:
        raise err(409, "builtin", "Встроенный пример нельзя удалить")
    store.delete(tid)
    return {"deleted": tid}


@router.post("/templates/{tid}/use")
async def templates_use(request: Request, tid: int):
    """Применить шаблон: настройки запуска и свои промпты записываются в текущие настройки; вопрос возвращается форме."""
    s = svc(request)
    store = TemplateStore(s.db)
    t = store.get(tid)
    if t is None:
        raise err(404, "not_found", str(tid))
    cfg = t["settings"]
    values: dict[str, Any] = {}
    if cfg.get("mode"):
        values["search.mode"] = cfg["mode"]
    if cfg.get("rag") is not None:
        values["rag.options"] = cfg["rag"]
    if cfg.get("params") is not None:
        values["model.params"] = cfg["params"]
    if cfg.get("scan") is not None or t["prompts"]:
        scan = {**(cfg.get("scan") or s.settings.get("scan.options")), "prompts": t["prompts"]}
        values["scan.options"] = scan
    applied = s.settings.set_many(values) if values else {}
    store.touch(tid)
    return {"template": store.get(tid), "applied": list(applied), "values": applied}


class BatchBody(BaseModel):
    ids: list[int]
    targets: list[str]


@router.post("/templates/batch", status_code=201)
async def templates_batch(request: Request, body: BatchBody):
    """Набор шаблонов: по одному запуску поиска на каждый шаблон по одним и тем же документам. Запуски встают в общую очередь;
    настройки пользователя не меняются. Не запустившиеся шаблоны перечисляются с причиной."""
    s = svc(request)
    ids = list(dict.fromkeys(body.ids))
    if not ids or len(ids) > 20:
        raise err(422, "bad_batch", "Выберите от 1 до 20 шаблонов")
    if not body.targets:
        raise err(422, "no_targets", "Не выбраны документы")
    store = TemplateStore(s.db)
    batch = uuid.uuid4().hex[:10]
    started: list[dict[str, Any]] = []
    failed: list[dict[str, Any]] = []
    for tid in ids:
        t = store.get(tid)
        if t is None:
            failed.append({"id": tid, "name": "", "reason": "not_found"})
            continue
        cfg = t["settings"]
        scan = {**(cfg.get("scan") or s.settings.get("scan.options")), "prompts": t["prompts"]}
        sb = ScanBody(question=t["question"], targets=body.targets, mode=cfg.get("mode") or str(s.settings.get("search.mode")), scan=scan,
                      rag=cfg.get("rag"), params=cfg.get("params"), batch=batch)
        try:
            task = (await search_scan(request, sb))["task"]
            store.touch(tid)
            started.append({"template_id": tid, "name": t["name"], "task_id": task["id"]})
        except HTTPException as exc:
            detail = exc.detail if isinstance(exc.detail, dict) else {}
            failed.append({"id": tid, "name": t["name"], "reason": detail.get("code") or str(exc.detail)})
    if not started:
        raise err(409, "batch_failed", "Ни один шаблон не удалось запустить", failed=failed)
    return {"batch": batch, "started": started, "failed": failed}


# --- профили ----------------------------------------------------------------------------------------------------
class ProfileBody(BaseModel):
    name: str
    label: str | None = None
    include_paths: bool = True
    overwrite_id: int | None = None


class ProfileApply(BaseModel):
    include_paths: bool = True


class ProfileRename(BaseModel):
    name: str
    label: str | None = None


class ProfileFile(BaseModel):
    path: str = ""
    include_paths: bool = True


async def _gpu_name(s) -> str | None:
    try:
        g = await s.ollama.gpu()
        if g.gpus:
            idx = min(int(s.settings.get("gpu.index")), len(g.gpus) - 1)
            return g.gpus[idx].name
    except Exception:  # noqa: BLE001
        pass
    return None


@router.get("/profiles")
async def profiles_list(request: Request):
    s = svc(request)
    return {"profiles": PF.ProfileStore(s.db, s.settings).list(), "default_label": PF.default_label(), "path_keys": sorted(PF.PATH_KEYS)}


@router.post("/profiles", status_code=201)
async def profiles_save(request: Request, body: ProfileBody):
    s = svc(request)
    name = body.name.strip()
    if not name:
        raise err(422, "no_name", "Нет названия")
    store = PF.ProfileStore(s.db, s.settings)
    if body.overwrite_id is not None and store.get(body.overwrite_id) is None:
        raise err(404, "not_found", str(body.overwrite_id))
    prof = store.save(name[:80], label=(body.label or "").strip() or None, gpu=await _gpu_name(s), include_paths=body.include_paths,
                      overwrite_id=body.overwrite_id)
    return {"profile": prof}


@router.post("/profiles/{pid}/apply")
async def profiles_apply(request: Request, pid: int, body: ProfileApply):
    s = svc(request)
    try:
        return PF.ProfileStore(s.db, s.settings).apply(pid, include_paths=body.include_paths)
    except KeyError:
        raise err(404, "not_found", str(pid))


@router.post("/profiles/{pid}/duplicate", status_code=201)
async def profiles_duplicate(request: Request, pid: int):
    s = svc(request)
    prof = PF.ProfileStore(s.db, s.settings).duplicate(pid)
    if prof is None:
        raise err(404, "not_found", str(pid))
    return {"profile": prof}


@router.put("/profiles/{pid}")
async def profiles_rename(request: Request, pid: int, body: ProfileRename):
    s = svc(request)
    store = PF.ProfileStore(s.db, s.settings)
    if store.get(pid) is None:
        raise err(404, "not_found", str(pid))
    if not body.name.strip():
        raise err(422, "no_name", "Нет названия")
    try:
        return {"profile": store.rename(pid, body.name.strip()[:80], (body.label or "").strip() or None)}
    except ValueError:
        raise err(409, "name_taken", body.name)


@router.delete("/profiles/{pid}")
async def profiles_delete(request: Request, pid: int):
    s = svc(request)
    if not PF.ProfileStore(s.db, s.settings).delete(pid):
        raise err(404, "not_found", str(pid))
    return {"deleted": pid}


@router.post("/profiles/{pid}/export")
async def profiles_export(request: Request, pid: int, body: ProfileFile):
    s = svc(request)
    store = PF.ProfileStore(s.db, s.settings)
    prof = store.get(pid)
    if prof is None:
        raise err(404, "not_found", str(pid))
    d = s.cfg.data_dir / "profiles"
    path = d / f"{PF.safe_name(prof['name'])}.json"
    await asyncio.to_thread(store.export, pid, path, include_paths=body.include_paths)
    return {"path": str(path), "name": path.name, "dir": str(d)}


@router.post("/profiles/import", status_code=201)
async def profiles_import(request: Request, body: ProfileFile):
    s = svc(request)
    path = Path(body.path)
    if not body.path.strip() or not path.is_file():
        raise err(404, "no_file", body.path)
    try:
        return await asyncio.to_thread(PF.ProfileStore(s.db, s.settings).import_file, path)
    except ValueError as exc:
        code = str(exc).split(":", 1)[0]
        raise err(422, code if code in ("not_a_profile", "unreadable") else "bad_profile", str(exc))


async def _detect_hardware(s) -> dict[str, Any]:
    """Видеопамять (nvidia-smi или ручное значение из настроек) и ОЗУ этого ПК."""
    import psutil
    vram_mb = None
    manual = float(s.settings.get("gpu.manual_vram_gb") or 0)
    try:
        g = await s.ollama.gpu()
        if g.gpus:
            vram_mb = g.gpus[min(int(s.settings.get("gpu.index")), len(g.gpus) - 1)].total_mb
    except Exception:  # noqa: BLE001
        vram_mb = None
    if vram_mb is None and manual > 0:
        vram_mb = int(manual * 1024)
    ram = int(psutil.virtual_memory().total)
    return {"vram_gb": round(vram_mb / 1024, 1) if vram_mb else None, "ram_gb": round(ram / 2**30, 1), "recommended": HW.detect(vram_mb, ram)}


@router.get("/hardware-profiles")
async def hardware_profiles(request: Request):
    """Готовые профили под сочетания VRAM + ОЗУ и профиль, подходящий этому ПК (если удалось определить железо)."""
    s = svc(request)
    return {"profiles": [{k: v for k, v in p.items() if k != "settings"} for p in HW.catalog()], "detected": await _detect_hardware(s)}


@router.post("/hardware-profiles/{pid}/apply")
async def hardware_profile_apply(request: Request, pid: str):
    """Наложить готовый профиль на текущие настройки (пути, документы и остальные настройки не меняются)."""
    s = svc(request)
    try:
        return await asyncio.to_thread(HW.apply, s.settings, pid)
    except KeyError:
        raise err(404, "not_found", pid)
    except SettingError as exc:
        raise err(422, exc.code, str(exc), key=exc.key)


@router.get("/profiles/suggest")
async def profiles_suggest(request: Request):
    """Первый запуск: профилей нет, видеокарта определена, предложение не отклонено → предложить профиль под неё."""
    s = svc(request)
    if s.settings.get("profiles.suggest_dismissed") or PF.ProfileStore(s.db, s.settings).list():
        return {"suggest": False}
    gpu = await _gpu_name(s)
    if not gpu:
        return {"suggest": False}
    hw = await _detect_hardware(s)
    return {"suggest": True, "gpu": gpu, "name": f"{PF.default_label()} · {gpu}", "label": PF.default_label(), "hardware": hw}


@router.post("/profiles/suggest/dismiss")
async def profiles_suggest_dismiss(request: Request):
    svc(request).settings.set_many({"profiles.suggest_dismissed": True})
    return {"dismissed": True}


# --- диагностика и лицензии -------------------------------------------------------------------------------------------
@router.get("/diagnostics/report")
async def diagnostics_report(request: Request):
    return {"text": await diagnostics.build(svc(request))}


@router.post("/diagnostics/save")
async def diagnostics_save(request: Request):
    s = svc(request)
    text = await diagnostics.build(s)
    path = export_dir(s) / f"diagnostics-{time.strftime('%Y%m%d-%H%M%S')}.txt"
    await asyncio.to_thread(path.write_text, text, "utf-8")
    return {"path": str(path), "dir": str(path.parent)}


LICENSES = [
    ("Preact", "10.x", "MIT"), ("htm", "3.1.1", "Apache-2.0"), ("pdf.js (pdfjs-dist)", "6.5.438", "Apache-2.0"),
    ("FastAPI", "0.162", "MIT"), ("Starlette", "—", "BSD-3-Clause"), ("uvicorn", "0.54", "BSD-3-Clause"), ("httpx", "0.28", "BSD-3-Clause"),
    ("NumPy", "2.x", "BSD-3-Clause"), ("psutil", "7.x", "BSD-3-Clause"), ("pypdfium2", "5.x", "Apache-2.0 / BSD-3-Clause"),
    ("openpyxl", "3.1", "MIT"), ("snowballstemmer", "3.x", "BSD-3-Clause"), ("RapidFuzz", "3.x", "MIT"), ("pywebview", "5–6", "BSD-3-Clause"),
    ("Docling (отдельное окружение)", "2.x", "MIT"), ("Ollama (отдельная программа)", "—", "MIT"),
]


@router.get("/system/licenses")
async def licenses(request: Request):
    return {"components": [{"name": n, "version": v, "license": lic} for n, v, lic in LICENSES],
            "files": ["THIRD_PARTY_LICENSES.txt", "static/vendor/pdfjs/LICENSE", "static/vendor/licenses/"],
            "text_available": (svc(request).cfg.root / "THIRD_PARTY_LICENSES.txt").is_file()}


@router.get("/system/licenses/text")
async def licenses_text(request: Request):
    """Полные тексты лицензий (файл собирает tools/gen_licenses.py при сборке комплекта)."""
    path = svc(request).cfg.root / "THIRD_PARTY_LICENSES.txt"
    if not path.is_file():
        raise err(404, "no_file", "THIRD_PARTY_LICENSES.txt")
    return {"text": await asyncio.to_thread(path.read_text, "utf-8")}
