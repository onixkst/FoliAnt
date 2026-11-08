"""Правила предупреждений о запуске модели. Чистые функции: данные приходят параметрами."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ..core.warnings import make, sort_warnings
from .models import ModelInfo
from .vram import VramEstimate, compare_with_fact

CHARS_PER_TOKEN_DEFAULT = 3.0       # консервативно для смеси русского и английского
PROMPT_OVERHEAD_TOKENS = 250        # системный промпт + шаблон пользовательского промпта (оценка)


@dataclass
class RunContext:
    ollama_up: bool
    models: dict[str, ModelInfo]               # по имени
    params: dict[str, Any]
    mode: str = "scan"                         # scan | rag | hybrid | rag_only | none
    llm: str = ""
    llm_final: str = ""
    embed: str = ""
    estimate: VramEstimate | None = None       # оценка для llm при params.num_ctx
    gpu_known: bool = False
    ps: list[dict[str, Any]] = field(default_factory=list)
    parallel: int = 1
    window: dict[str, Any] | None = None       # {size, unit: chars|tokens, overlap}
    chars_per_token: float = CHARS_PER_TOKEN_DEFAULT


def window_budget(window: dict[str, Any], num_ctx: int, num_predict: int, chars_per_token: float) -> dict[str, int]:
    size = int(window.get("size") or 0)
    tokens = size if window.get("unit") == "tokens" else int(size / max(chars_per_token, 0.5))
    need = tokens + PROMPT_OVERHEAD_TOKENS + max(num_predict, 0)
    return {"window_tokens": tokens, "need": need, "num_ctx": num_ctx, "over": need - num_ctx}


def _find(models: dict[str, ModelInfo], name: str) -> ModelInfo | None:
    return models.get(name) or (models.get(f"{name}:latest") if ":" not in name else None)


def check_run(ctx: RunContext) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    p = ctx.params
    num_ctx = int(p.get("num_ctx") or 0)
    if not ctx.ollama_up:
        out.append(make("OLLAMA_DOWN", fix={"kind": "start_ollama"}))
        return out   # остальное без сервера бессмысленно

    needs_llm = ctx.mode in ("scan", "rag", "hybrid")
    needs_embed = ctx.mode in ("rag", "hybrid", "rag_only")
    llm = _find(ctx.models, ctx.llm) if ctx.llm else None
    if needs_llm:
        if not ctx.llm or llm is None:
            out.append(make("MODEL_MISSING", model=ctx.llm or "—", fix={"kind": "open_page", "page": "models"}))
        for extra in {ctx.llm_final} - {"", ctx.llm}:
            if _find(ctx.models, extra) is None:
                out.append(make("MODEL_MISSING", model=extra, fix={"kind": "open_page", "page": "models"}))
    if needs_embed:
        emb = _find(ctx.models, ctx.embed) if ctx.embed else None
        if not ctx.embed:
            out.append(make("EMBED_MODEL_NOT_SET", fix={"kind": "open_page", "page": "models"}))
        elif emb is None:
            out.append(make("MODEL_MISSING", model=ctx.embed, fix={"kind": "open_page", "page": "models"}))

    if llm is not None:
        if llm.context_length and num_ctx > llm.context_length:
            out.append(make("CTX_GT_MODEL_MAX", num_ctx=num_ctx, max=llm.context_length,
                            fix={"kind": "set_param", "key": "num_ctx", "value": llm.context_length}))
        if not ctx.gpu_known:
            out.append(make("GPU_UNKNOWN", fix={"kind": "open_page", "page": "memory"}))
        elif ctx.estimate is not None:
            e = ctx.estimate
            if e.level == "red":
                out.append(make("VRAM_EXCEEDED", need=round(e.total_gb, 1), have=round(e.available_gb or 0, 1),
                                rough=e.rough, fix=_ctx_fix(e, num_ctx)))
            elif e.level == "yellow":
                out.append(make("VRAM_TIGHT", need=round(e.total_gb, 1), have=round(e.available_gb or 0, 1),
                                rough=e.rough, fix=_ctx_fix(e, num_ctx)))

    for entry in ctx.ps:
        if int(entry.get("size") or 0) and int(entry.get("size_vram") or 0) < int(entry["size"]) * 0.97:
            frac = compare_with_fact(ctx.estimate, entry)["gpu_fraction"] if ctx.estimate else None
            out.append(make("MODEL_ON_CPU", model=entry.get("name", "?"),
                            percent=round((frac if frac is not None else entry["size_vram"] / entry["size"]) * 100),
                            fix={"kind": "unload_models"}))
    # сверка оценки с фактом: только для активной LLM и только если она загружена с тем же контекстом
    for entry in ctx.ps:
        if ctx.estimate is not None and entry.get("name") == ctx.llm and entry.get("size") \
                and int(entry.get("context_length") or 0) == num_ctx:
            diff = compare_with_fact(ctx.estimate, entry)["estimate_diff"]
            if diff is not None and abs(diff) > 0.3:
                out.append(make("VRAM_ESTIMATE_OFF", diff=round(diff * 100)))
    if p.get("think") is True:
        out.append(make("THINK_ON_SLOW"))
    if ctx.parallel > 1:
        out.append(make("PARALLEL_NO_EFFECT", n=ctx.parallel))
    if ctx.window and num_ctx:
        b = window_budget(ctx.window, num_ctx, int(p.get("num_predict") or 0), ctx.chars_per_token)
        if b["over"] > 0:
            level = "error" if b["window_tokens"] + PROMPT_OVERHEAD_TOKENS >= num_ctx else "warn"
            out.append(make("WINDOW_GT_CTX", level=level, **b))
    return sort_warnings(out)


def _ctx_fix(e: VramEstimate, num_ctx: int) -> dict[str, Any] | None:
    """Предложить меньший num_ctx: сначала такой, при котором оценка «зелёная» (запас > 1 ГБ), иначе — «жёлтая» (влезает).

    Шаг 1024, не меньше 2048. Если даже при минимальном контексте не влезает (веса слишком велики) — None.
    """
    if e.kv_gb <= 0 or e.available_gb is None or num_ctx <= 2048:
        return None
    per_token_gb = e.kv_gb / num_ctx
    for margin in (1.0, 0.0):
        room = e.available_gb - e.weights_gb - e.overhead_gb - margin
        if room <= 0:
            continue
        fit = int(room / per_token_gb) // 1024 * 1024
        if 2048 <= fit < num_ctx:
            return {"kind": "set_param", "key": "num_ctx", "value": fit}
    return None
