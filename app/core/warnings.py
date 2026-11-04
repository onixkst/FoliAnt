"""Единый каталог предупреждений (п. 11 ТЗ). Тексты — в i18n: `warn.<CODE>.title|body|action` (+ `fix` для кнопки).

Предупреждение — словарь {code, level, params, fix?}. Автоисправление `fix` — небольшой описатель действия,
которое интерфейс умеет выполнить: set_param | start_ollama | unload_models | open_page | set_setting.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class WarnDef:
    level: str            # уровень по умолчанию: info | warn | error
    stage: str            # этап, на котором правило начинает вычисляться


CATALOG: dict[str, WarnDef] = {
    "OLLAMA_DOWN": WarnDef("error", "M1"),
    "MODEL_MISSING": WarnDef("error", "M1"),
    "WINDOW_GT_CTX": WarnDef("error", "M1"),
    "PROMPT_TRUNCATED": WarnDef("warn", "M3"),
    "CTX_GT_MODEL_MAX": WarnDef("warn", "M1"),
    "VRAM_TIGHT": WarnDef("warn", "M1"),
    "VRAM_EXCEEDED": WarnDef("warn", "M1"),
    "MODEL_ON_CPU": WarnDef("warn", "M1"),
    "GPU_UNKNOWN": WarnDef("info", "M1"),
    "EMBED_MODEL_NOT_SET": WarnDef("error", "M1"),
    "EMBED_CHUNK_TOO_LONG": WarnDef("warn", "M4"),
    "EMBED_ENGLISH_ONLY": WarnDef("info", "M4"),
    "INDEX_STALE": WarnDef("warn", "M4"),
    "NO_PAGE_MARKERS": WarnDef("warn", "M3"),
    "MD_NEWER_THAN_SRC": WarnDef("info", "M2"),
    "SRC_CHANGED": WarnDef("info", "M2"),
    "DOCLING_MISSING": WarnDef("error", "M2"),
    "DOCLING_MODELS_MISSING": WarnDef("error", "M2"),
    "OCR_LANG_MISSING": WarnDef("warn", "M2"),
    "DOCLING_NO_GPU": WarnDef("info", "M2"),
    "VRAM_SHARED": WarnDef("warn", "M2"),
    "PAGES_EMPTY": WarnDef("warn", "M2"),
    "THINK_ON_SLOW": WarnDef("info", "M1"),
    "PARALLEL_NO_EFFECT": WarnDef("info", "M1"),
    "DISK_LOW": WarnDef("warn", "M2"),
    # дополнительные коды (не из таблицы ТЗ, но нужны для явных сообщений)
    "VRAM_ESTIMATE_OFF": WarnDef("info", "M1"),
    "DOCLING_NO_PAGE_RANGE": WarnDef("info", "M2"),
    "DOCLING_NO_PAGE_NO": WarnDef("info", "M2"),
    "DOCLING_OPTION_IGNORED": WarnDef("info", "M2"),
    "DOCLING_FILE_FAILED": WarnDef("warn", "M2"),
    "DEMO_NOTICE": WarnDef("warn", "M0"),
    # M3: полный скан
    "ANSWER_CUT": WarnDef("warn", "M3"),
    "EMPTY_ANSWERS": WarnDef("warn", "M3"),
    "CITATIONS_UNVERIFIED": WarnDef("warn", "M3"),
    "FINAL_TWO_STAGE": WarnDef("info", "M3"),
    "FINDINGS_CLIPPED": WarnDef("warn", "M3"),
    "SCAN_FILE_CHANGED": WarnDef("warn", "M3"),
    "SCAN_BAD_UTF8": WarnDef("warn", "M3"),
    "SCAN_FINAL_FAILED": WarnDef("error", "M3"),
    # M4: индекс, RAG, гибрид
    "RAG_CONTEXT_CLIPPED": WarnDef("warn", "M4"),
    "HYBRID_CAPPED": WarnDef("warn", "M4"),
    "HYBRID_NO_SAVINGS": WarnDef("info", "M4"),
    "HYBRID_EMPTY": WarnDef("warn", "M4"),
    "NO_FTS_INDEX": WarnDef("error", "M4"),
}
LEVEL_ORDER = {"error": 0, "warn": 1, "info": 2}


def make(code: str, level: str | None = None, fix: dict[str, Any] | None = None, **params: Any) -> dict[str, Any]:
    if code not in CATALOG:
        raise KeyError(code)
    w: dict[str, Any] = {"code": code, "level": level or CATALOG[code].level, "params": params}
    if fix:
        w["fix"] = fix
    return w


def sort_warnings(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(items, key=lambda w: LEVEL_ORDER.get(w["level"], 9))
