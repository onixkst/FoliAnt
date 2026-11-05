"""Чистые части индекса — чанки, ключевой поиск (FTS5), хранилище, векторный поиск, RRF, окна гибрида."""
from __future__ import annotations

import numpy as np
import pytest

from app.core.db import Database
from app.rag import fts, options as RO
from app.rag.chunks import make_chunks, strip_markers
from app.rag.hybrid import _expand, _split_long, merge_spans
from app.rag.retrieve import Hit, retrieve, vector_search
from app.rag.store import IndexStore, blob_to_vec, normalize_rows, vec_to_blob

MD = ("# doc\n\n[Стр. 1]\n\nПитание узла осуществляется от источника напряжением 5 В.\n\nРегистр REG\\_0x1F задаёт режим работы.\n\n"
      "[Стр. 2]\n\nШина I2C работает на скорости 400 кГц. Код ошибки E07 означает отсутствие связи.\n\n[Стр. 3]\n\nГарантийный срок 24 месяца.\n")


@pytest.fixture
def db(tmp_path):
    return Database(tmp_path / "t.db")


def test_chunks_strip_markers_and_keep_pages():
    assert strip_markers("[Стр. 1]\n\nтекст\n\n\n\n[Стр. 2]\nещё") == "текст\n\nещё"
    ch = make_chunks(MD, 120, 20)
    assert len(ch) >= 3 and all("[Стр." not in c.text for c in ch)
    assert ch[0].page_lo == 1 and ch[-1].page_hi == 3 and [c.idx for c in ch] == list(range(len(ch)))
    assert all(c.page_lo <= c.page_hi for c in ch) and all(0 <= c.start < c.end <= len(MD) for c in ch)
    assert make_chunks("", 100, 10) == [] and make_chunks("[Стр. 1]\n\n", 100, 10) == []


def test_stems_and_index_text():
    assert fts.stem("напряжением") == fts.stem("Напряжение") and fts.stem("voltages") == fts.stem("voltage")
    assert fts.stem("0x1F") == "0x1f" and fts.stem("I2C") == "i2c" and fts.stem("Ёлка") == fts.stem("елка")
    assert fts.index_text("REG\\_0x1F задаёт режим") == "reg 0x1f " + fts.stem("задаёт") + " " + fts.stem("режим")


def test_query_builder_phrases_symbols_and_modes():
    q = fts.build_query('Какое напряжение питания REG_0x1F "скорость шины"')
    assert '"reg 0x1f"' in q.match and '"скорост шин"' in q.match and " OR " in q.match
    assert "какое" not in q.terms and fts.stem("напряжение") in q.terms
    assert " AND " in fts.build_query("I2C скорость", mode="all").match
    assert not fts.build_query("   ?! ") and fts.build_query("«точная фраза»").match == f'"{fts.stem("точная")} {fts.stem("фраза")}"'
    assert fts.highlight_words("Напряжением питания и напряжение", [fts.stem("напряжение")]) == ["Напряжением", "напряжение"]


def test_query_without_stemmer_falls_back_to_prefix(monkeypatch):
    monkeypatch.setattr(fts, "_RU", None)
    monkeypatch.setattr(fts, "_EN", None)
    fts.stem.cache_clear()                                  # кэш основ слов хранит результаты со стеммером
    try:
        q = fts.build_query("напряжение REG_0x1F")
        assert q.match == '"напряжение" * OR "reg 0x1f"'
    finally:
        monkeypatch.undo()
        fts.stem.cache_clear()
    assert fts.stem("напряжением") == fts.stem("напряжение")


def test_options_validation_and_model_hints():
    d = RO.validate({})
    assert d["top_k"] == 8 and d["hybrid_top_k"] == 30 and d["use_fts"] and d["chunk_size"] == 1200
    for bad in ({"top_k": 0}, {"threshold": 2}, {"chunk_unit": "words"}, {"chunk_size": 200, "chunk_overlap": 200}, {"use_fts": 1}):
        with pytest.raises(RO.RagOptionError):
            RO.validate(bad)
    assert RO.default_prefixes("nomic-embed-text:latest") == ("search_query: ", "search_document: ")
    assert RO.default_prefixes("multilingual-e5-large") == ("query: ", "passage: ") and RO.default_prefixes("bge-m3:latest") == ("", "")
    assert RO.prefixes({"query_prefix": "Q: ", "doc_prefix": ""}, "nomic-embed-text") == ("Q: ", "search_document: ")
    assert RO.is_multilingual("bge-m3:latest") and RO.is_multilingual("qwen3-embedding:4b") and not RO.is_multilingual("nomic-embed-text")
    assert RO.chunk_chars({"chunk_size": 100, "chunk_unit": "tokens", "chunk_overlap": 10}, 3.0) == (300, 30)


# ---------------------------------- хранилище ---------------------------------------------------
def build(db, tmp_path, text=MD, name="doc.md", size=120, ov=20):
    f = tmp_path / name
    f.write_text(text, encoding="utf-8")
    st = IndexStore(db)
    chunks = make_chunks(text, size, ov)
    from app.docling.docs import sha256_file
    doc_id = st.replace_doc(f, text, sha256_file(f), size, ov, chunks)
    return st, f, doc_id, chunks


def test_store_fts_finds_symbols_phrases_and_escaped_markdown(db, tmp_path):
    st, f, doc_id, chunks = build(db, tmp_path)
    ids = lambda m: {st.chunks([c])[c]["idx"] for c, _ in st.fts_search(m)}
    reg = fts.build_query("REG_0x1F")
    assert ids(reg.match) and any("REG" in st.chunks([c])[c]["text"] for c, _ in st.fts_search(reg.match))
    assert ids(fts.build_query("E07").match) and ids(fts.build_query("напряжение питания", mode="all").match)
    assert ids(fts.build_query("«скорости 400»").match) and not ids(fts.build_query("турбина").match)
    assert st.fts_search("") == [] and st.fts_search('"unbalanced') == []              # странный ввод не роняет поиск


def test_store_state_transitions(db, tmp_path):
    st, f, doc_id, chunks = build(db, tmp_path)
    assert st.state_of(f, 120, 20, None, "").state == "fresh"
    assert st.state_of(f, 200, 20, None, "").state == "params" and st.state_of(f, 120, 30, None, "").state == "params"
    assert st.state_of(f, 120, 20, "m1", "").state == "model"                          # эмбеддингов ещё нет
    rows = st.pending(doc_id)
    st.set_embeddings([r["id"] for r in rows[:-1]], normalize_rows(np.ones((len(rows) - 1, 4))))
    st.finish_embeddings(doc_id, "m1", "", 4)
    assert st.state_of(f, 120, 20, "m1", "").state == "incomplete"
    st.set_embeddings([rows[-1]["id"]], normalize_rows(np.ones((1, 4))))
    assert st.state_of(f, 120, 20, "m1", "").state == "fresh"
    assert st.state_of(f, 120, 20, "m2", "").state == "model" and st.state_of(f, 120, 20, "m1", "passage: ").state == "model"
    assert st.state_of(tmp_path / "нет.md", 120, 20, None, "").state == "missing"
    f.write_text(MD + "\nновый текст", encoding="utf-8")
    assert st.state_of(f, 120, 20, "m1", "").state == "changed"
    f.write_text(MD, encoding="utf-8")                                                  # тот же текст (другой mtime) — хеш совпал
    assert st.state_of(f, 120, 20, "m1", "").state == "fresh"


def test_replace_doc_removes_old_chunks_and_fts_rows(db, tmp_path):
    st, f, doc_id, chunks = build(db, tmp_path)
    n_before = db.query_one("SELECT COUNT(*) AS n FROM chunks_fts")["n"]
    st2, f2, doc2, chunks2 = build(db, tmp_path, text="[Стр. 1]\n\nсовсем другой текст про турбины и реакторы\n")
    assert db.query_one("SELECT COUNT(*) AS n FROM chunks")["n"] == len(chunks2) == db.query_one("SELECT COUNT(*) AS n FROM chunks_fts")["n"]
    assert n_before > len(chunks2) and not st.fts_search(fts.build_query("I2C").match)
    assert st.delete([str(f)]) == 1 and st.summary()["docs"] == 0 and db.query_one("SELECT COUNT(*) AS n FROM chunks_fts")["n"] == 0


def test_blob_roundtrip_and_vector_search(db, tmp_path):
    v = np.array([[3.0, 4.0, 0.0]])
    assert np.allclose(blob_to_vec(vec_to_blob(normalize_rows(v)[0])), [0.6, 0.8, 0.0])
    st, f, doc_id, chunks = build(db, tmp_path)
    rows = st.pending(doc_id)
    mat = np.eye(len(rows), 4 if len(rows) <= 4 else len(rows), dtype=np.float32)
    st.set_embeddings([r["id"] for r in rows], mat)
    st.finish_embeddings(doc_id, "m", "", mat.shape[1])
    q = mat[2]
    hits = vector_search(st, q, [doc_id], "m", 3)
    assert hits[0][0] == rows[2]["id"] and abs(hits[0][1] - 1.0) < 1e-6 and len(hits) == 3
    assert vector_search(st, q, [doc_id], "other-model", 3) == [] and vector_search(st, q, [doc_id], "m", 3, threshold=0.99)[0][1] > 0.99
    assert vector_search(st, np.ones(7), [doc_id], "m", 3) == []                        # другая размерность — не падаем


def _embedded(db, tmp_path, vecs_by_text):
    st, f, doc_id, chunks = build(db, tmp_path, size=100, ov=10)
    rows = st.pending(doc_id)
    dim = 8
    rng = np.random.default_rng(1)
    st.set_embeddings([r["id"] for r in rows], normalize_rows(rng.normal(size=(len(rows), dim))))
    st.finish_embeddings(doc_id, "m", "", dim)
    return st, doc_id, rows, dim


def test_retrieve_fuses_embeddings_and_keywords_and_adds_neighbors(db, tmp_path):
    st, doc_id, rows, dim = _embedded(db, tmp_path, None)
    target = next(r for r in rows if "E07" in r["text"])
    qvec = np.zeros(dim, dtype=np.float32)
    qvec[0] = 1.0
    hits, q = retrieve(st, doc_ids=[doc_id], question="код ошибки E07", qvec=qvec, model="m", top_k=3, use_fts=True)
    assert any(h.chunk_id == target["id"] for h in hits) and len(hits) <= 3
    top = next(h for h in hits if h.chunk_id == target["id"])
    assert top.src in ("fts", "both") and top.terms and "E07" in " ".join(top.terms).upper()
    hits_n, _ = retrieve(st, doc_ids=[doc_id], question="код ошибки E07", qvec=qvec, model="m", top_k=1, use_fts=True, neighbors=1)
    assert len(hits_n) >= 2 and any(h.src == "neighbor" for h in hits_n)
    only, _ = retrieve(st, doc_ids=[doc_id], question="E07", qvec=None, model=None, top_k=5, fts_only=True)
    assert only and all(h.score is None and h.src == "fts" for h in only)
    none, _ = retrieve(st, doc_ids=[], question="E07", qvec=None, model=None, top_k=5, fts_only=True)
    assert none == []                                                                   # вне области поиска — ничего


def test_hit_properties():
    h = Hit(1, 1, "/x/Руководство.md", 0, 0, 10, 2, 3, "t")
    assert h.name == "Руководство" and h.where == "стр. 2-3" and Hit(1, 1, "a.md", 0, 0, 1, 4, 4, "t").where == "стр. 4"
    assert Hit(1, 1, "a.md", 0, 0, 1, None, None, "t").where == ""


# ---------------------------------- окна гибрида -------------------------------------------------
def test_merge_expand_and_split_spans():
    assert merge_spans([(0, 100, 0.1), (90, 200, 0.5), (300, 400, 0.2), (400, 450, 0.3)]) == [(0, 200, 0.5), (300, 450, 0.3)]
    h = Hit(1, 1, "a.md", 0, 480, 520, None, None, "t")
    assert _expand(h, 200, 10_000) == (400, 600)
    assert _expand(Hit(1, 1, "a.md", 0, 0, 20, None, None, "t"), 200, 10_000) == (0, 200)             # у начала
    assert _expand(Hit(1, 1, "a.md", 0, 9_980, 10_000, None, None, "t"), 200, 10_000) == (9_800, 10_000)   # у конца
    assert _expand(Hit(1, 1, "a.md", 0, 0, 50, None, None, "t"), 200, 120) == (0, 120)                # документ короче окна
    text = "строка\n" * 300
    parts = _split_long(text, 0, len(text), 500, 50)
    assert len(parts) > 3 and all(b - a <= 500 for a, b in parts) and parts[0][0] == 0 and parts[-1][1] == len(text)
    assert _split_long(text, 10, 400, 500, 50) == [(10, 400)]


# ---------------------------------- HyDE и переранжирование ---------------------------------------------------
import asyncio  # noqa: E402

from app.ollama.client import ChatResult, OllamaError  # noqa: E402
from app.rag import boost  # noqa: E402
from app.rag.retrieve import Hit  # noqa: E402


class FakeOllama:
    def __init__(self, reply="", error=None):
        self.reply, self.error, self.calls = reply, error, []
        self.catalog = {}
        outer = self

        class Client:
            async def chat(self, model, messages, **kw):
                outer.calls.append((model, messages, kw))
                if outer.error:
                    raise outer.error
                return ChatResult(outer.reply)
        self.client = Client()


def hit(i, text):
    return Hit(chunk_id=i, doc_id=1, md_path="/a.md", idx=i, start=0, end=len(text), page_lo=1, page_hi=1, text=text)


def test_parse_scores_accepts_json_and_plain_numbers_and_rejects_short_answers():
    assert boost.parse_scores("[3, 9, 0]", 3) == [3.0, 9.0, 0.0]
    assert boost.parse_scores("Оценки: [2, 15, 1]", 3) == [2.0, 10.0, 1.0]          # значения обрезаются до 0..10
    assert boost.parse_scores("4 8 6", 3) == [4.0, 8.0, 6.0]
    assert boost.parse_scores("[1, 2]", 3) is None and boost.parse_scores("нет оценок", 2) is None


def test_rerank_orders_by_model_score_keeps_ties_stable_and_trims():
    hits = [hit(0, "a"), hit(1, "b"), hit(2, "c"), hit(3, "d")]
    ai = FakeOllama("[2, 9, 9, 5]")
    out, ok = asyncio.run(boost.rerank(ai, "m", "вопрос?", hits, 3, {}))
    assert ok and [h.chunk_id for h in out] == [1, 2, 3]
    assert "[1] a" in ai.calls[0][1][1]["content"] and "вопрос?" in ai.calls[0][1][1]["content"]


def test_rerank_keeps_original_order_when_the_model_is_useless_or_fails():
    hits = [hit(0, "a"), hit(1, "b"), hit(2, "c")]
    out, ok = asyncio.run(boost.rerank(FakeOllama("не знаю"), "m", "q", hits, 2, {}))
    assert not ok and [h.chunk_id for h in out] == [0, 1]
    out, ok = asyncio.run(boost.rerank(FakeOllama(error=OllamaError("http_error", "x")), "m", "q", hits, 2, {}))
    assert not ok and [h.chunk_id for h in out] == [0, 1]
    assert asyncio.run(boost.rerank(FakeOllama(), "m", "q", hits[:1], 5, {})) == (hits[:1], True)


def test_hyde_returns_the_hypothetical_answer_or_empty_on_model_errors():
    assert asyncio.run(boost.hypothetical_answer(FakeOllama("  Напряжение 5 В.  "), "m", "Какое напряжение?", {})) == "Напряжение 5 В."
    assert asyncio.run(boost.hypothetical_answer(FakeOllama(error=OllamaError("http_error", "x")), "m", "q", {})) == ""
