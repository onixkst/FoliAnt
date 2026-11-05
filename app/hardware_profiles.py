"""Готовые профили под конфигурацию ПК: объём видеопамяти (VRAM) и оперативной памяти (ОЗУ) в ГБ при 8 ядрах CPU.

Профиль — набор значений нескольких настроек (контекст модели, окна скана, параметры RAG и Docling), который накладывается на текущие
настройки поверх: остальные настройки и пути не меняются. Значения выводятся из двух таблиц: от VRAM зависит всё, что связано с
языковой моделью (контекст, окно, параллельность), от ОЗУ — то, что работает на процессоре (Docling, эмбеддинги, время «тёплого» воркера).
"""
from __future__ import annotations

from typing import Any

from .core.settings import SettingsStore

CORES = 8
COMBOS: tuple[tuple[int, int], ...] = ((8, 16), (8, 32), (12, 16), (12, 32), (16, 16), (16, 32), (16, 64), (24, 32), (24, 64))

# По видеопамяти: контекст модели, окно скана (символы), перекрытие, параллельность, поиск и итог, тип KV-кэша, время жизни модели
VRAM_TIERS: dict[int, dict[str, Any]] = {
    8: {"num_ctx": 8192, "window": 10000, "overlap": 1500, "parallel": 1, "top_k": 8, "hybrid_top_k": 30, "final_predict": 2000,
        "kv": "q8_0", "overhead_gb": 1.0, "keep_alive": "5m", "unload_models": True, "unload_ollama_for_docling": True},
    12: {"num_ctx": 16384, "window": 20000, "overlap": 3000, "parallel": 1, "top_k": 10, "hybrid_top_k": 40, "final_predict": 2500,
         "kv": "q8_0", "overhead_gb": 1.0, "keep_alive": "5m", "unload_models": True, "unload_ollama_for_docling": True},
    16: {"num_ctx": 24576, "window": 30000, "overlap": 4500, "parallel": 1, "top_k": 12, "hybrid_top_k": 50, "final_predict": 3000,
         "kv": "f16", "overhead_gb": 0.5, "keep_alive": "10m", "unload_models": False, "unload_ollama_for_docling": True},
    24: {"num_ctx": 32768, "window": 40000, "overlap": 6000, "parallel": 2, "top_k": 16, "hybrid_top_k": 60, "final_predict": 4000,
         "kv": "f16", "overhead_gb": 0.5, "keep_alive": "15m", "unload_models": False, "unload_ollama_for_docling": False},
}
# По ОЗУ: пачка эмбеддингов, потоки и порция страниц Docling, сколько минут держать воркер Docling «тёплым»
RAM_TIERS: dict[int, dict[str, Any]] = {
    16: {"embed_batch": 8, "docling_threads": 4, "portion_pages": 5, "keep_warm_min": 0},
    32: {"embed_batch": 16, "docling_threads": 8, "portion_pages": 10, "keep_warm_min": 5},
    64: {"embed_batch": 32, "docling_threads": 8, "portion_pages": 20, "keep_warm_min": 15},
}


def profile_id(vram: int, ram: int) -> str:
    return f"{vram}-{ram}"


def build(vram: int, ram: int, cores: int = CORES) -> dict[str, Any]:
    """Профиль для пары (VRAM, ОЗУ): `settings` — частичные значения по ключам настроек, `summary` — главное для показа."""
    v, r = VRAM_TIERS[vram], RAM_TIERS[ram]
    threads = min(cores, r["docling_threads"])
    settings: dict[str, Any] = {
        "model.params": {"num_ctx": v["num_ctx"], "keep_alive": v["keep_alive"], "num_thread": cores},
        "scan.options": {"window_size": v["window"], "window_unit": "chars", "overlap": v["overlap"], "parallel": v["parallel"],
                         "final_num_predict": v["final_predict"], "unload_after": v["unload_models"]},
        "rag.options": {"top_k": v["top_k"], "hybrid_top_k": v["hybrid_top_k"], "batch": r["embed_batch"], "unload_after": v["unload_models"]},
        "docling.options": {"num_threads": threads, "portion_pages": r["portion_pages"], "unload_ollama": v["unload_ollama_for_docling"]},
        "docling.keep_warm_min": r["keep_warm_min"],
        "ollama.server_env": {"OLLAMA_FLASH_ATTENTION": "1", "OLLAMA_KV_CACHE_TYPE": v["kv"], "OLLAMA_NUM_PARALLEL": str(v["parallel"])},
        "vram.kv_cache_type": v["kv"], "vram.parallel": v["parallel"], "vram.overhead_gb": v["overhead_gb"],
    }
    summary = {"num_ctx": v["num_ctx"], "window_size": v["window"], "overlap": v["overlap"], "parallel": v["parallel"], "top_k": v["top_k"],
               "hybrid_top_k": v["hybrid_top_k"], "final_num_predict": v["final_predict"], "kv_cache": v["kv"], "keep_alive": v["keep_alive"],
               "embed_batch": r["embed_batch"], "docling_threads": threads, "portion_pages": r["portion_pages"], "keep_warm_min": r["keep_warm_min"],
               "unload_models": v["unload_models"], "unload_ollama_for_docling": v["unload_ollama_for_docling"]}
    return {"id": profile_id(vram, ram), "vram_gb": vram, "ram_gb": ram, "cores": cores, "settings": settings, "summary": summary}


def catalog() -> list[dict[str, Any]]:
    return [build(v, r) for v, r in COMBOS]


def get(pid: str) -> dict[str, Any] | None:
    return next((p for p in catalog() if p["id"] == pid), None)


def detect(vram_mb: int | None, ram_bytes: int | None) -> str | None:
    """Самый мощный профиль из списка, который помещается в обнаруженное железо (с запасом 8 % на округления и резерв системы)."""
    if not vram_mb or not ram_bytes:
        return None
    vram_gb, ram_gb = vram_mb / 1024, ram_bytes / 2**30
    fits = [(v, r) for v, r in COMBOS if v <= vram_gb * 1.08 and r <= ram_gb * 1.08]
    return profile_id(*max(fits)) if fits else None


def apply(settings: SettingsStore, pid: str) -> dict[str, Any]:
    """Наложить профиль на текущие настройки: словари объединяются с имеющимися значениями, скаляры заменяются."""
    prof = get(pid)
    if prof is None:
        raise KeyError(pid)
    values: dict[str, Any] = {}
    for key, part in prof["settings"].items():
        values[key] = {**dict(settings.get(key) or {}), **part} if isinstance(part, dict) else part
    applied = settings.set_many({k: v for k, v in values.items() if k not in settings.overrides})
    return {"id": pid, "applied": sorted(applied), "summary": prof["summary"]}
