"""M7: поведение на больших объёмах (документ на 300+ страниц, десятки тысяч чанков) — щедрые границы времени, чтобы ловить деградацию."""
from __future__ import annotations

import random
import time

import numpy as np
import pytest

from app.core.db import Database
from app.rag import fts
from app.rag.chunks import make_chunks
from app.rag.retrieve import retrieve, vector_search
from app.rag.store import IndexStore, normalize_rows
from app.scan import windows as W

WORDS = "узел связи питание напряжение регистр режим ток частота шина адрес скорость датчик температура защита сброс запись память".split()


def big_doc(pages: int, lines: int = 12, seed: int = 1) -> str:
    rnd = random.Random(seed)
    out = ["# большой документ\n"]
    for p in range(1, pages + 1):
        out.append(f"\n[Стр. {p}]\n")
        for i in range(lines):
            out.append("\n" + " ".join(rnd.choice(WORDS) for _ in range(rnd.randint(8, 18))) + f". Пункт {p}.{i}\n")
        if p % 40 == 0:
            out.append(f"\nКод ошибки ZQ{p}-X означает редкую неисправность номер {p}.\n")
    return "".join(out)


def timed(fn, limit: float, label: str):
    t0 = time.perf_counter()
    res = fn()
    dt = time.perf_counter() - t0
    assert dt < limit, f"{label}: {dt:.2f} с (лимит {limit} с)"
    return res


def test_windows_and_pager_on_a_400_page_document():
    text = big_doc(400)
    assert len(text) > 400_000
    wins = timed(lambda: list(W.windows(text, 10000, 1500)), 1.0, "нарезка окон")
    pager = W.make_pager(text)
    assert len(wins) > 40 and wins[-1][1] == len(text)
    timed(lambda: [pager(s, e) for s, e in wins], 1.0, "страницы окон")
    assert pager(*wins[0]).startswith("стр. 1") and pager(*wins[-1]).endswith("400")


def test_index_search_scales_to_tens_of_thousands_of_chunks(tmp_path):
    db = Database(tmp_path / "big.db")
    st = IndexStore(db)
    total = 0
    for d in range(12):                                                        # 12 документов по 330 страниц
        f = tmp_path / f"doc{d}.md"
        text = big_doc(330, seed=d)
        f.write_text(text, encoding="utf-8")
        chunks = timed(lambda: make_chunks(text, 600, 100), 3.0, "чанкование")
        timed(lambda: st.replace_doc(f, text, f"sha{d}", 600, 100, chunks), 15.0, "запись документа и FTS")
        total += len(chunks)
    assert total > 8000, total
    ids = [r["id"] for r in db.query("SELECT id FROM index_docs")]
    q = fts.build_query("код ошибки ZQ200-X", mode="all")
    hits = timed(lambda: st.fts_search(q.match, 1000), 1.0, "FTS по > 8 тыс. чанков")
    assert len(hits) >= 12                                                     # в каждом документе есть такая строка
    # векторы: 8 тыс. × 256
    rng = np.random.default_rng(0)
    rows = db.query("SELECT id, doc_id FROM chunks")
    dim = 256
    mat = normalize_rows(rng.normal(size=(len(rows), dim)))
    with db.transaction() as conn:
        for r, v in zip(rows, mat):
            conn.execute("UPDATE chunks SET emb=? WHERE id=?", (v.tobytes(), r["id"]))
    for i in ids:
        db.execute("UPDATE index_docs SET emb_model='m', dim=? WHERE id=?", (dim, i))
    got = timed(lambda: vector_search(st, mat[5], ids, "m", 10), 3.0, "загрузка векторов и косинусный поиск")
    assert got[0][0] == rows[5]["id"] and abs(got[0][1] - 1.0) < 1e-4
    hits2, _ = timed(lambda: retrieve(st, doc_ids=ids, question="код ошибки ZQ120-X", qvec=mat[7], model="m", top_k=8, use_fts=True), 4.0, "RAG-отбор со слиянием")
    assert len(hits2) == 8 and any("ZQ120" in h.text for h in hits2)           # точный код найден ключевым поиском, а не случайным вектором


def test_plan_cache_makes_repeated_summaries_cheap(tmp_path):
    from app.api import search_api
    for i in range(300):
        (tmp_path / f"f{i:03}.md").write_text(big_doc(3, seed=i), encoding="utf-8")
    so = {"window_size": 10000, "window_unit": "chars", "overlap": 1500, "glob": "*.md", "recursive": True}
    first = timed(lambda: search_api._plan_files([str(tmp_path)], so), 15.0, "сводка по 300 файлам (холодная)")
    second = timed(lambda: search_api._plan_files([str(tmp_path)], so), 2.0, "сводка по 300 файлам (из кэша)")
    assert first["files"] == second["files"] == 300 and first["windows"] == second["windows"] >= 300
