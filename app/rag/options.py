"""Параметры индекса и поиска RAG/гибрида (настройка `rag.options`) и подсказки по эмбеддинг-моделям."""
from __future__ import annotations

import re
from typing import Any

UNITS = ("chars", "tokens")
WORDS_MATCH = ("all", "any")
CPT_EMBED = 2.5                    # консервативно: символов на токен для оценки чанка эмбеддинг-модели

# key: (type, default, min, max, options)
SPEC: dict[str, tuple[str, Any, float | None, float | None, tuple[str, ...] | None]] = {
    "chunk_size": ("int", 1200, 100, 200_000, None),
    "chunk_unit": ("enum", "chars", None, None, UNITS),
    "chunk_overlap": ("int", 200, 0, 100_000, None),
    "batch": ("int", 16, 1, 512, None),
    "query_prefix": ("str", "", None, None, None),       # пусто = по имени модели (см. default_prefixes)
    "doc_prefix": ("str", "", None, None, None),
    "top_k": ("int", 8, 1, 1000, None),
    "hybrid_top_k": ("int", 30, 1, 5000, None),
    "threshold": ("float", 0.0, 0.0, 1.0, None),
    "neighbors": ("int", 0, 0, 5, None),
    "use_fts": ("bool", True, None, None, None),
    "fts_weight": ("float", 1.0, 0.0, 10.0, None),
    "words_match": ("enum", "all", None, None, WORDS_MATCH),
    "words_limit": ("int", 50, 1, 1000, None),
    "no_llm": ("bool", False, None, None, None),
    "max_windows": ("int", 0, 0, 1_000_000, None),
    "unload_after": ("bool", True, None, None, None),
    "hyde": ("bool", False, None, None, None),            # перед поиском модель пишет ответ-гипотезу, и ищем по вопросу вместе с ней
    "rerank": ("bool", False, None, None, None),          # модель переоценивает найденные чанки перед ответом
    "rerank_pool": ("int", 20, 3, 200, None),             # сколько кандидатов отдать на переоценку
    "rerank_model": ("str", "", None, None, None),        # пусто = модель поиска
}
DEFAULTS: dict[str, Any] = {k: v[1] for k, v in SPEC.items()}


class RagOptionError(ValueError):
    def __init__(self, code: str, key: str, message: str = ""):
        super().__init__(message or f"{key}: {code}")
        self.code = code
        self.key = key


def spec() -> dict[str, Any]:
    return {"defs": [{"key": k, "type": t, "default": d, "min": lo, "max": hi, "options": list(o) if o else None}
                     for k, (t, d, lo, hi, o) in SPEC.items()], "defaults": DEFAULTS}


def _coerce(key: str, value: Any) -> Any:
    typ, _, lo, hi, opts = SPEC[key]
    if typ == "bool":
        if isinstance(value, bool):
            return value
        raise RagOptionError("bad_type", key, "ожидалось true/false")
    if typ == "enum":
        if value in (opts or ()):
            return value
        raise RagOptionError("bad_option", key, f"допустимо: {', '.join(opts or ())}")
    if typ == "str":
        if isinstance(value, str):
            return value if key.endswith("prefix") else value.strip()      # пробел в конце префикса значим
        raise RagOptionError("bad_type", key, "ожидалась строка")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise RagOptionError("bad_type", key, "ожидалось число")
    v: Any = int(value) if typ == "int" else float(value)
    if typ == "int" and float(value) != v:
        raise RagOptionError("bad_type", key, "ожидалось целое")
    if lo is not None and v < lo:
        raise RagOptionError("out_of_range", key, f"минимум {lo}")
    if hi is not None and v > hi:
        raise RagOptionError("out_of_range", key, f"максимум {hi}")
    return v


def validate(opts: dict[str, Any] | None) -> dict[str, Any]:
    out = dict(DEFAULTS)
    for k, v in (opts or {}).items():
        if k in SPEC:
            out[k] = _coerce(k, v)
    if out["chunk_overlap"] >= out["chunk_size"]:
        raise RagOptionError("overlap_ge_chunk", "chunk_overlap", "перекрытие должно быть меньше чанка")
    return out


# --- модели -----------------------------------------------------------------------------------------
_PREFIXES = (
    (re.compile(r"nomic-embed", re.I), ("search_query: ", "search_document: ")),
    (re.compile(r"(^|[/_:-])e5([-_:]|$)|multilingual-e5", re.I), ("query: ", "passage: ")),
)
_MULTILINGUAL = re.compile(r"(bge-m3|qwen3-embedding|embeddinggemma|jina-embeddings-v[34]|multilingual|paraphrase-multi|labse|xlm|"
                           r"nomic-embed-text-v2|snowflake-arctic-embed2|granite-embedding:278m|gte-multilingual)", re.I)


def default_prefixes(model: str) -> tuple[str, str]:
    """(префикс запроса, префикс документа) по семейству модели: nomic → search_*, e5 → query/passage, иначе пусто."""
    for rx, pair in _PREFIXES:
        if rx.search(model or ""):
            return pair
    return ("", "")


def prefixes(opts: dict[str, Any], model: str) -> tuple[str, str]:
    q, d = default_prefixes(model)
    return (opts.get("query_prefix") or q, opts.get("doc_prefix") or d)


def is_multilingual(model: str) -> bool:
    return bool(_MULTILINGUAL.search(model or ""))


def chunk_chars(opts: dict[str, Any], cpt: float = 3.0) -> tuple[int, int]:
    """(размер, перекрытие) чанка в символах."""
    if opts["chunk_unit"] == "tokens":
        size, ov = int(opts["chunk_size"] * cpt), int(opts["chunk_overlap"] * cpt)
    else:
        size, ov = int(opts["chunk_size"]), int(opts["chunk_overlap"])
    size = max(100, size)
    return size, max(0, min(ov, size - 1))
