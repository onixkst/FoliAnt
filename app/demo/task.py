"""Фиктивная задача `demo.fake`: проверка движка (пауза, отмена, ETA, продолжение, ошибки шагов).

Тексты интерфейса берутся из i18n по ключам; записи журнала — технические, на английском.
"""
from __future__ import annotations

import asyncio
import random

from ..core.tasks import TaskContext, TaskKind

DEFAULTS = {
    "steps": 40,            # число шагов
    "step_seconds": 0.4,    # средняя длительность шага
    "jitter": 0.3,          # разброс длительности (доля)
    "uneven": True,         # шаги разного «веса» (как окна разной длины)
    "unit": "windows",      # windows | pages | files | chunks
    "fail_steps": [],       # номера шагов (с 1), которые завершатся ошибкой (задача продолжится)
    "warn_steps": [],       # номера шагов, на которых выдаётся предупреждение
    "found_every": 4,       # каждый N-й шаг «находка» (0 = никогда)
    "stream": True,         # имитировать потоковый ответ модели
    "crash_at": 0,          # >0: упасть с исключением на этом шаге (проверка FAILED)
    "seed": None,
}


async def run_demo(ctx: TaskContext) -> None:
    p = {**DEFAULTS, **ctx.params}
    steps = max(1, int(p["steps"]))
    step_s = max(0.0, float(p["step_seconds"]))
    rng = random.Random(p["seed"])
    only = {str(k) for k in (p.get("only_keys") or [])}
    fail = {int(x) for x in p["fail_steps"]}
    warn = {int(x) for x in p["warn_steps"]}
    weights = [rng.choice((1, 1, 2, 3)) if p["uneven"] else 1 for _ in range(steps)]

    ctx.set_stages([("read", "stage.demo.read"), ("window", "stage.demo.window"),
                    ("model", "stage.demo.model"), ("found", "stage.demo.found")])
    ctx.set_total(steps, weight=sum(weights), unit=str(p["unit"]))
    ctx.log("info", f"demo task started: steps={steps} step_seconds={step_s} resume={ctx.resume}")
    done_before = set(ctx.checkpoints("step:"))
    if done_before:
        ctx.log("info", f"resuming: {len(done_before)} steps already done")

    for i in range(1, steps + 1):
        await ctx.checkpoint()
        key = str(i)
        w = weights[i - 1]
        if f"step:{i}" in done_before or (only and key not in only):
            ctx.skip(1, w)
            continue

        ctx.stage("read", n=i, total=steps)
        ctx.set_current(f"Question: demo\nWindow {i}/{steps}, weight {w}")
        ctx.stream_reset()
        await asyncio.sleep(step_s * 0.15 * (1 + rng.uniform(-p["jitter"], p["jitter"])))
        ctx.stage("window", n=i, total=steps)
        await asyncio.sleep(step_s * 0.15)
        ctx.stage("model", n=i, total=steps)
        model_time = step_s * 0.7 * w / 1.5 * (1 + rng.uniform(-p["jitter"], p["jitter"]))
        pieces = 12 if p["stream"] else 1
        for _ in range(pieces):
            await asyncio.sleep(max(0.0, model_time / pieces))
            if p["stream"]:
                ctx.stream(rng.choice(("value ", "of the ", "parameter ", "is set ", "to 42; ", "see page ")))
        ctx.metrics(tokens_per_s=round(rng.uniform(28, 41), 1), prompt_tokens=int(1500 * w * rng.uniform(0.9, 1.1)),
                    vram_gb=round(6.2 + rng.uniform(-0.2, 0.2), 2), gpu_util=int(rng.uniform(70, 99)))

        if p["crash_at"] and i == int(p["crash_at"]):
            raise RuntimeError(f"demo crash at step {i}")
        if i in warn:
            ctx.warn("DEMO_NOTICE", level="warn", step=i)
        if i in fail:
            ctx.error_item(key, f"window {i}", "demo error: model returned an empty response")
            ctx.log("warn", f"step {i} failed, continuing")
            ctx.advance(1, w, label=f"window {i}")
            continue
        if p["found_every"] and i % int(p["found_every"]) == 0:
            ctx.stage("found", n=i)
            ctx.counter("found")
            ctx.item({"window": i, "text": f"demo finding from window {i}"})
        ctx.save_checkpoint(f"step:{i}")
        ctx.log("info", f"step {i}/{steps} done")
        ctx.advance(1, w, label=f"window {i}")

    ctx.log("info", "demo task finished")


KIND = TaskKind("demo.fake", run_demo, default_title="@task.demo.title", heavy=True,
                resumable=True, supports_retry_failed=True)
