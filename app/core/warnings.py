"""Единый каталог предупреждений. Тексты — в i18n: `warn.<CODE>.title|body|action` (+ `fix` для кнопки).

Предупреждение — словарь {code, level, params, fix?}. Автоисправление `fix` — небольшой описатель действия,
которое интерфейс умеет выполнить: set_param | start_ollama | unload_models | open_page | set_setting.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class WarnDef:
    level: str            # уровень по умолчанию: info | warn | error


CATALOG: dict[str, WarnDef] = {
    "OLLAMA_DOWN": WarnDef("error"),
    "MODEL_MISSING": WarnDef("error"),
    "WINDOW_GT_CTX": WarnDef("error"),
    "PROMPT_TRUNCATED": WarnDef("warn"),
    "CTX_GT_MODEL_MAX": WarnDef("warn"),
    "VRAM_TIGHT": WarnDef("warn"),
    "VRAM_EXCEEDED": WarnDef("warn"),
    "MODEL_ON_CPU": WarnDef("warn"),
    "GPU_UNKNOWN": WarnDef("info"),
    "EMBED_MODEL_NOT_SET": WarnDef("error"),
    "EMBED_CHUNK_TOO_LONG": WarnDef("warn"),
    "EMBED_ENGLISH_ONLY": WarnDef("info"),
    "INDEX_STALE": WarnDef("warn"),
    "NO_PAGE_MARKERS": WarnDef("warn"),
    "MD_NEWER_THAN_SRC": WarnDef("info"),
    "SRC_CHANGED": WarnDef("info"),
    "DOCLING_MISSING": WarnDef("error"),
    "DOCLING_MODELS_MISSING": WarnDef("error"),
    "OCR_LANG_MISSING": WarnDef("warn"),
    "DOCLING_NO_GPU": WarnDef("info"),
    "VRAM_SHARED": WarnDef("warn"),
    "PAGES_EMPTY": WarnDef("warn"),
    "THINK_ON_SLOW": WarnDef("info"),
    "PARALLEL_NO_EFFECT": WarnDef("info"),
    "DISK_LOW": WarnDef("warn"),
    # дополнительные коды для явных сообщений
    "VRAM_ESTIMATE_OFF": WarnDef("info"),
    "DOCLING_NO_PAGE_RANGE": WarnDef("info"),
    "DOCLING_NO_PAGE_NO": WarnDef("info"),
    "DOCLING_OPTION_IGNORED": WarnDef("info"),
    "DOCLING_FILE_FAILED": WarnDef("warn"),
    "DEMO_NOTICE": WarnDef("warn"),
    # полный скан
    "ANSWER_CUT": WarnDef("warn"),
    "EMPTY_ANSWERS": WarnDef("warn"),
    "CITATIONS_UNVERIFIED": WarnDef("warn"),
    "FINAL_TWO_STAGE": WarnDef("info"),
    "FINDINGS_CLIPPED": WarnDef("warn"),
    "SCAN_FILE_CHANGED": WarnDef("warn"),
    "SCAN_BAD_UTF8": WarnDef("warn"),
    "SCAN_FINAL_FAILED": WarnDef("error"),
    # индекс, RAG, гибрид
    "RAG_CONTEXT_CLIPPED": WarnDef("warn"),
    "HYBRID_CAPPED": WarnDef("warn"),
    "HYBRID_NO_SAVINGS": WarnDef("info"),
    "HYBRID_EMPTY": WarnDef("warn"),
    "NO_FTS_INDEX": WarnDef("error"),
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
