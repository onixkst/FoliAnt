"""Состояние индекса для выбранной области поиска и предупреждения о нём (п. 8.3, 11 ТЗ)."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from ..core.warnings import make
from . import options as RO
from .store import IndexStore

STALE_STATES = ("changed", "params", "model", "incomplete")
_CYR = re.compile(r"[А-Яа-яЁё]")


def _has_cyrillic(files: list[Path]) -> bool:
    for f in files[:12]:
        try:
            with open(f, "r", encoding="utf-8", errors="replace") as fh:
                if _CYR.search(fh.read(4000)):
                    return True
        except OSError:
            continue
    return False


def index_status(db, files: list[Path], rag: dict[str, Any], model: str | None, want_emb: bool) -> dict[str, Any]:
    store = IndexStore(db)
    size, ov = RO.chunk_chars(rag)
    _, doc_prefix = RO.prefixes(rag, model or "")
    states = [store.state_of(f, size, ov, model if want_emb else None, doc_prefix) for f in files]
    counts: dict[str, int] = {}
    for s in states:
        counts[s.state] = counts.get(s.state, 0) + 1
    fresh = counts.get("fresh", 0)
    return {"total": len(files), "fresh": fresh, "missing": counts.get("missing", 0) + counts.get("unreadable", 0),
            "stale": sum(counts.get(k, 0) for k in STALE_STATES), "states": counts,
            "chunks": sum(s.n_chunks for s in states if s.state == "fresh"), "chunk_chars": size, "overlap": ov,
            "model": model if want_emb else None, "with_embeddings": want_emb, "cyrillic": _has_cyrillic(files)}


def index_warnings(status: dict[str, Any], model: str | None, model_ctx: int | None) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    if status["total"] and status["fresh"] < status["total"]:
        out.append(make("INDEX_STALE", level="error" if status["fresh"] == 0 else "warn", missing=status["missing"], stale=status["stale"],
                        fix={"kind": "build_index"}))
    if status["with_embeddings"] and model:
        if model_ctx and status["chunk_chars"] / RO.CPT_EMBED > model_ctx * 0.95:
            out.append(make("EMBED_CHUNK_TOO_LONG", model=model, chunk_tokens=int(status["chunk_chars"] / RO.CPT_EMBED), ctx=model_ctx))
        if status["cyrillic"] and not RO.is_multilingual(model):
            out.append(make("EMBED_ENGLISH_ONLY", model=model))
    return out
