"""API раздела «Модели»: статус и запуск Ollama, список моделей, GPU, оценка VRAM, параметры, предупреждения."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel

from ..core.settings import SettingError
from ..ollama import params as P
from ..ollama import rules, vram
from ..ollama.client import ModelMissing, OllamaDown, OllamaError
from .deps import err, svc

router = APIRouter()


def _raise(exc: OllamaError):
    if isinstance(exc, OllamaDown):
        raise err(503, "ollama_down", str(exc))
    if isinstance(exc, ModelMissing):
        raise err(404, "model_missing", str(exc))
    status = {"timeout": 504, "exe_not_found": 409, "already_starting": 409}.get(exc.code, 502)
    raise err(status, exc.code, str(exc))


@router.get("/ollama/status")
async def ollama_status(request: Request):
    return await svc(request).ollama.status()


@router.post("/ollama/start")
async def ollama_start(request: Request):
    try:
        return await svc(request).ollama.start_server()
    except OllamaError as exc:
        _raise(exc)


@router.post("/ollama/stop")
async def ollama_stop(request: Request):
    return {"stopped": await svc(request).ollama.stop_server()}


@router.get("/ollama/env")
async def ollama_env():
    """Переменные OLLAMA_* в окружении пользователя (по ним видно, как настроен сервер, запущенный не программой)."""
    from .. import platform_win
    return {"vars": platform_win.read_env_vars("OLLAMA_")}


@router.get("/models")
async def list_models(request: Request, refresh: bool = True):
    o = svc(request).ollama
    status = await o.status()
    if status["state"] != "connected":
        return {"ollama": status, "models": [], "ps": []}
    try:
        models = await o.models(refresh=refresh)
        ps = await o.ps()
    except OllamaError as exc:
        _raise(exc)
    loaded = {p.get("name"): p for p in ps}
    return {"ollama": status, "ps": ps,
            "models": [{**m.to_dict(), "loaded": loaded.get(m.name)} for m in models]}


class UnloadBody(BaseModel):
    model: str | None = None      # None — выгрузить все загруженные


@router.post("/models/unload")
async def unload(request: Request, body: UnloadBody):
    o = svc(request).ollama
    try:
        names = [body.model] if body.model else [p["name"] for p in await o.ps()]
        for n in names:
            await o.client.unload(n)
        return {"unloaded": names, "ps": await o.ps()}
    except OllamaError as exc:
        _raise(exc)


class KindBody(BaseModel):
    model: str
    kind: str | None = None       # llm | embedding | None (сбросить ручную пометку)


@router.put("/models/kind")
async def set_kind(request: Request, body: KindBody):
    s = svc(request)
    over = s.ollama.kind_overrides()
    if body.kind is None:
        over.pop(body.model, None)
    else:
        over[body.model] = body.kind
    try:
        s.settings.set_many({"models.kind_overrides": over})
    except SettingError as exc:
        raise err(422, exc.code, str(exc))
    return {"overrides": over}


@router.get("/gpu")
async def gpu_info(request: Request, fresh: bool = False):
    s = svc(request)
    res = await s.ollama.gpu(fresh)
    try:
        ps = await s.ollama.ps()
    except OllamaError:
        ps = []
    avail, _ = await s.ollama.available_vram_mb(ps)
    return {**res.to_dict(), "manual_vram_gb": s.settings.get("gpu.manual_vram_gb"), "index": s.settings.get("gpu.index"),
            "available_gb": None if avail is None else round(avail / 1024, 2),
            "held_by_ollama_gb": round(sum(int(p.get("size_vram") or 0) for p in ps) / vram.GB, 2)}


@router.get("/params/spec")
async def params_spec():
    return P.spec()


class EstimateBody(BaseModel):
    model: str
    num_ctx: int | None = None
    parallel: int | None = None
    kv_type: str | None = None


async def _estimate(s, model_name: str, num_ctx: int, parallel: int, kv_type: str):
    o = s.ollama
    models = await o.models(refresh=False)
    m = o.catalog.get(model_name)
    if m is None:
        raise err(404, "model_missing", model_name)
    try:
        ps = await o.ps()
    except OllamaError:
        ps = []
    avail, gpu = await o.available_vram_mb(ps)
    est = vram.estimate(m, num_ctx, available_mb=avail, kv_type=kv_type, parallel=parallel,
                        overhead_gb=float(s.settings.get("vram.overhead_gb")))
    fact = next((vram.compare_with_fact(est, p) for p in ps if p.get("name") == m.name), None)
    return m, est, ps, gpu, fact, models


@router.post("/vram/estimate")
async def vram_estimate(request: Request, body: EstimateBody):
    s = svc(request)
    params = s.settings.get("model.params")
    try:
        m, est, _, gpu, fact, _ = await _estimate(
            s, body.model, body.num_ctx or int(params["num_ctx"]), body.parallel or int(s.settings.get("vram.parallel")),
            body.kv_type or str(s.settings.get("vram.kv_cache_type")))
    except OllamaError as exc:
        _raise(exc)
    return {"estimate": est.to_dict(), "gpu_state": gpu.state, "fact": fact, "model_max_ctx": m.context_length}


class CheckBody(BaseModel):
    mode: str = "scan"
    llm: str | None = None
    llm_final: str | None = None
    embed: str | None = None
    params: dict[str, Any] | None = None
    window: dict[str, Any] | None = None
    parallel: int | None = None


@router.post("/warnings/check")
async def check_warnings(request: Request, body: CheckBody):
    s = svc(request)
    o = s.ollama
    st = await o.status()
    try:
        params = P.validate_params(body.params if body.params is not None else s.settings.get("model.params"))
    except P.ParamError as exc:
        raise err(422, exc.code, str(exc), key=exc.key)
    llm = body.llm if body.llm is not None else s.settings.get("models.llm")
    llm_final = body.llm_final if body.llm_final is not None else s.settings.get("models.llm_final")
    embed = body.embed if body.embed is not None else s.settings.get("models.embed")
    parallel = body.parallel or int(s.settings.get("vram.parallel"))
    if st["state"] != "connected":
        ctx = rules.RunContext(False, {}, params, body.mode)
        return {"warnings": rules.check_run(ctx), "estimate": None}
    try:
        models = await o.models(refresh=False)
        ps = await o.ps()
    except OllamaError as exc:
        _raise(exc)
    by_name = {m.name: m for m in models}
    est = None
    gpu_known = False
    target = o.catalog.get(llm) if llm else None
    avail, gpu = await o.available_vram_mb(ps)
    gpu_known = avail is not None
    if target is not None:
        est = vram.estimate(target, int(params["num_ctx"]), available_mb=avail,
                            kv_type=str(s.settings.get("vram.kv_cache_type")), parallel=parallel,
                            overhead_gb=float(s.settings.get("vram.overhead_gb")))
    ctx = rules.RunContext(True, by_name, params, body.mode, llm or "", llm_final or "", embed or "", est, gpu_known,
                           ps, parallel, body.window)
    return {"warnings": rules.check_run(ctx), "estimate": est.to_dict() if est else None}
