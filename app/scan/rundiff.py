"""Сравнение двух запусков поиска одного вопроса: какие находки совпали, какие есть только в одном из них."""
from __future__ import annotations

from typing import Any

from ..core.db import Database, loads
from .compare import _similarity
from .store import ScanStore

MATCH_MIN = 0.6          # минимальное сходство текстов, чтобы считать находки одной и той же


def _pages_overlap(x: dict[str, Any], y: dict[str, Any]) -> bool:
    lo1, hi1, lo2, hi2 = x.get("page_lo"), x.get("page_hi"), y.get("page_lo"), y.get("page_hi")
    if None in (lo1, lo2):
        return True                       # страниц нет (нет маркеров): сравниваем только по тексту
    return lo1 <= (hi2 or lo2) and lo2 <= (hi1 or lo1)


def _side(db: Database, tid: str) -> dict[str, Any]:
    row = db.query_one("SELECT * FROM tasks WHERE id=?", (tid,))
    if row is None:
        raise KeyError(tid)
    params = loads(row["params_json"], {})
    res = ScanStore(db).result(tid) or {}
    finds = ScanStore(db).findings(tid)
    quotes = {"ok": sum(f["q_ok"] for f in finds), "near": sum(f["q_near"] for f in finds), "bad": sum(f["q_bad"] for f in finds)}
    return {"id": tid, "kind": row["kind"], "title": row["title"], "question": params.get("question") or "", "mode": params.get("mode") or "",
            "model": res.get("llm") or params.get("llm") or "", "state": row["state"], "duration_s": row["duration_s"],
            "created": row["started"] or row["created"], "found": len(finds), "quotes": quotes, "final_text": res.get("final_text") or "",
            "findings": finds}


def diff_runs(db: Database, a: str, b: str) -> dict[str, Any]:
    """Сопоставить находки запусков A и B (один документ, пересекающиеся страницы, сходство текста ≥ 0,6)."""
    sa, sb = _side(db, a), _side(db, b)
    unmatched_b = list(range(len(sb["findings"])))
    rows: list[dict[str, Any]] = []
    sims: list[float] = []
    for fa in sa["findings"]:
        best, best_sim = None, 0.0
        for i in unmatched_b:
            fb = sb["findings"][i]
            if fb["doc"] != fa["doc"] or not _pages_overlap(fa, fb):
                continue
            sim = _similarity(fa["text"], fb["text"])
            if sim > best_sim:
                best, best_sim = i, sim
        if best is not None and best_sim >= MATCH_MIN:
            unmatched_b.remove(best)
            fb = sb["findings"][best]
            sims.append(best_sim)
            rows.append({"cls": "both", "doc": fa["doc"], "md_path": fa["md_path"], "where_a": fa["where"], "where_b": fb["where"],
                         "text_a": fa["text"], "text_b": fb["text"], "similarity": round(best_sim, 3)})
        else:
            rows.append({"cls": "only_a", "doc": fa["doc"], "md_path": fa["md_path"], "where_a": fa["where"], "where_b": "",
                         "text_a": fa["text"], "text_b": "", "similarity": None})
    for i in unmatched_b:
        fb = sb["findings"][i]
        rows.append({"cls": "only_b", "doc": fb["doc"], "md_path": fb["md_path"], "where_a": "", "where_b": fb["where"],
                     "text_a": "", "text_b": fb["text"], "similarity": None})
    counts = {k: sum(1 for r in rows if r["cls"] == k) for k in ("both", "only_a", "only_b")}
    for s in (sa, sb):
        s.pop("findings")
    return {"a": sa, "b": sb, "rows": rows, "counts": counts, "avg_similarity": round(sum(sims) / len(sims), 3) if sims else None,
            "final_similarity": round(_similarity(sa["final_text"], sb["final_text"]), 3) if sa["final_text"] and sb["final_text"] else None}
