"""Отбор чанков: косинусная близость (numpy), ключевой поиск (FTS5), слияние рангов RRF, соседние чанки (п. 8.3–8.5 ТЗ)."""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from . import fts
from .store import IndexStore, normalize_rows

RRF_K = 60


@dataclass
class Hit:
    chunk_id: int
    doc_id: int
    md_path: str
    idx: int
    start: int
    end: int
    page_lo: int | None
    page_hi: int | None
    text: str
    score: float | None = None          # косинус (эмбеддинги) либо None
    bm25: float | None = None
    src: str = "emb"                    # emb | fts | both | neighbor
    fused: float = 0.0
    terms: list[str] = field(default_factory=list)

    @property
    def name(self) -> str:
        import os
        return os.path.splitext(os.path.basename(self.md_path))[0]

    @property
    def where(self) -> str:
        if self.page_lo is None:
            return ""
        return f"стр. {self.page_lo}" if self.page_lo == self.page_hi else f"стр. {self.page_lo}-{self.page_hi}"


def vector_search(store: IndexStore, qvec: np.ndarray, doc_ids: list[int], model: str, top_k: int,
                  threshold: float = 0.0) -> list[tuple[int, float]]:
    mat, ids, _ = store.load_vectors(doc_ids, model)
    if not ids:
        return []
    q = normalize_rows(np.asarray(qvec, dtype=np.float32).reshape(1, -1))[0]
    if mat.shape[1] != q.shape[0]:
        return []
    scores = mat @ q
    k = min(top_k, len(ids))
    top = np.argpartition(-scores, k - 1)[:k]
    top = top[np.argsort(-scores[top])]
    return [(ids[i], float(scores[i])) for i in top if scores[i] >= threshold]


def retrieve(store: IndexStore, *, doc_ids: list[int], question: str, qvec: np.ndarray | None, model: str | None, top_k: int,
             threshold: float = 0.0, use_fts: bool = True, fts_weight: float = 1.0, fts_mode: str = "any",
             neighbors: int = 0, fts_only: bool = False) -> tuple[list[Hit], fts.Query]:
    """Лучшие чанки области поиска. `fts_only` — без эмбеддингов (режим «Только точные слова»)."""
    scope = set(doc_ids)
    q = fts.build_query(question, mode=fts_mode) if (use_fts or fts_only) else fts.Query()
    emb: list[tuple[int, float]] = []
    if not fts_only and qvec is not None and model:
        emb = vector_search(store, qvec, doc_ids, model, top_k * 3 if use_fts else top_k, threshold)
    kw: list[tuple[int, float]] = []
    if q and (use_fts or fts_only):
        cand = store.fts_search(q.match, 5000)
        if cand:
            meta = store.chunks([c for c, _ in cand])
            kw = [(c, b) for c, b in cand if c in meta and meta[c]["doc_id"] in scope]
    fused: dict[int, float] = {}
    cos = dict(emb)
    bm = dict(kw)
    for r, (cid, _) in enumerate(emb):
        fused[cid] = fused.get(cid, 0.0) + 1.0 / (RRF_K + r)
    for r, (cid, _) in enumerate(kw):
        fused[cid] = fused.get(cid, 0.0) + (fts_weight if emb else 1.0) / (RRF_K + r)
    order = sorted(fused, key=lambda c: -fused[c])[:top_k]
    extra_ids: list[int] = []
    meta = store.chunks(order)
    near: dict[int, int] = {}
    if neighbors:
        for cid in order:
            for nid in store.neighbor_ids(meta[cid]["doc_id"], meta[cid]["idx"], neighbors):
                if nid not in fused and nid not in near:
                    near[nid] = cid
                    extra_ids.append(nid)
        meta.update(store.chunks(extra_ids))
    hits: list[Hit] = []
    for cid in order + extra_ids:
        m = meta[cid]
        is_near = cid in near
        src = "neighbor" if is_near else ("both" if cid in cos and cid in bm else "emb" if cid in cos else "fts")
        h = Hit(cid, m["doc_id"], m["md_path"], m["idx"], m["start"], m["end"], m["page_lo"], m["page_hi"], m["text"],
                cos.get(cid), bm.get(cid), src, fused.get(cid, fused.get(near.get(cid, -1), 0.0) - 1e-9))
        h.terms = fts.highlight_words(h.text, q.terms) if q else []
        hits.append(h)
    hits.sort(key=lambda h: -h.fused)
    return hits, q
