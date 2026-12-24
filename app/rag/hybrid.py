"""Режим «Гибрид»: отбор подозрительных мест эмбеддингами и ключевым поиском → окна для чтения моделью."""
from __future__ import annotations

import asyncio
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from ..ollama.client import OllamaClient
from ..scan import windows as W
from . import boost
from . import options as RO
from .retrieve import Hit, retrieve
from .store import IndexStore, normalize_rows


async def embed_question(client: OllamaClient, model: str, question: str, prefix: str, keep_alive: str | None = "5m") -> np.ndarray:
    res = await client.embed(model, [prefix + question], keep_alive=keep_alive)
    return normalize_rows(np.asarray(res.vectors, dtype=np.float32))[0]


@dataclass
class Selection:
    spans: dict[str, list[tuple[int, int, float]]] = field(default_factory=dict)   # md_path → [(start, end, score)]
    hits: list[Hit] = field(default_factory=list)
    possible: int = 0                       # сколько окон дал бы полный скан тех же документов (≈)
    capped: int = 0                         # сколько окон отброшено лимитом «максимум окон»

    @property
    def selected(self) -> int:
        return sum(len(v) for v in self.spans.values())

    @property
    def savings_pct(self) -> int:
        return max(0, round(100 * (1 - self.selected / self.possible))) if self.possible else 0


def merge_spans(spans: list[tuple[int, int, float]]) -> list[tuple[int, int, float]]:
    """Склеить перекрывающиеся и соседние окна (оценка — максимум)."""
    out: list[list[float]] = []
    for s, e, sc in sorted(spans):
        if out and s <= out[-1][1]:
            out[-1][1] = max(out[-1][1], e)
            out[-1][2] = max(out[-1][2], sc)
        else:
            out.append([s, e, sc])
    return [(int(a), int(b), c) for a, b, c in out]


def _expand(hit: Hit, win: int, length: int) -> tuple[int, int]:
    """Окно размера `win` с центром на чанке, не выходящее за документ."""
    c = (hit.start + hit.end) // 2
    s = max(0, c - win // 2)
    e = min(length, s + win)
    s = max(0, e - win)
    return s, e


def _split_long(text: str, s: int, e: int, win: int, overlap: int) -> list[tuple[int, int]]:
    """Склеенное окно длиннее `win` режется обратно на окна не больше `win` (иначе промпт не поместится в контекст)."""
    if e - s <= win:
        return [(s, e)]
    return [(s + a, s + b) for a, b in W.windows(text[s:e], win, min(overlap, win - 1))]


async def select_spans(ollama, store: IndexStore, *, question: str, md_paths: list[str], embed_model: str, rag: dict[str, Any],
                       win_chars: int, overlap_chars: int, llm: str = "", params: dict[str, Any] | None = None) -> Selection:
    """`llm` и `params` нужны только для HyDE и переранжирования (`rag.hyde`, `rag.rerank`); без модели эти шаги пропускаются."""
    ids = store.doc_ids_for(md_paths)
    if not ids:
        return Selection()
    qp, _ = RO.prefixes(rag, embed_model)
    params = params or {}
    query_text = question
    if rag.get("hyde") and llm:
        hyp = await boost.hypothetical_answer(ollama, llm, question, params)
        query_text = f"{question}\n{hyp}" if hyp else question
    qvec = await embed_question(ollama.client, embed_model, query_text, qp)
    reranker = (rag.get("rerank_model") or llm) if rag.get("rerank") else ""
    top_k = max(rag["hybrid_top_k"], rag["rerank_pool"]) if reranker else rag["hybrid_top_k"]
    hits, _q = await asyncio.to_thread(
        retrieve, store, doc_ids=list(ids.values()), question=question, qvec=qvec, model=embed_model, top_k=top_k,
        threshold=rag["threshold"], use_fts=rag["use_fts"], fts_weight=rag["fts_weight"], fts_mode="any", neighbors=0)
    if reranker and len(hits) > 1:
        hits, _ok = await boost.rerank(ollama, reranker, question, hits, rag["hybrid_top_k"], params)
    sel = Selection(hits=hits)
    by_doc: dict[str, list[tuple[int, int, float]]] = {}
    chars: dict[str, int] = {}
    for h in hits:
        doc = store.doc_by_id(h.doc_id)
        length = int(doc["chars"]) if doc else h.end
        chars[h.md_path] = length
        s, e = _expand(h, win_chars, length)
        by_doc.setdefault(h.md_path, []).append((s, e, h.fused))
    step = max(1, win_chars - overlap_chars)
    for md in md_paths:
        row = store.doc(md)
        if row:
            sel.possible += max(1, math.ceil(row["chars"] / step))
    for md, spans in by_doc.items():
        merged = merge_spans(spans)
        text = await asyncio.to_thread(lambda p=md: Path(p).read_text(encoding="utf-8-sig", errors="replace"))
        out: list[tuple[int, int, float]] = []
        for s, e, sc in merged:
            out.extend((a, b, sc) for a, b in _split_long(text, s, min(e, len(text)), win_chars, overlap_chars))
        sel.spans[md] = out
    limit = int(rag["max_windows"])
    if limit and sel.selected > limit:
        flat = sorted(((sc, md, i) for md, v in sel.spans.items() for i, (_, _, sc) in enumerate(v)), reverse=True)[:limit]
        keep: dict[str, set[int]] = {}
        for _, md, i in flat:
            keep.setdefault(md, set()).add(i)
        sel.capped = sel.selected - limit
        sel.spans = {md: [x for i, x in enumerate(v) if i in keep.get(md, set())] for md, v in sel.spans.items()}
        sel.spans = {md: v for md, v in sel.spans.items() if v}
    return sel
