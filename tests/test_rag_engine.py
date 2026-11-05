"""Индекс, RAG, гибрид и «точные слова» на заглушке Ollama."""
from __future__ import annotations

import time

import pytest

from app.ollama.client import OllamaClient, OllamaDown
from conftest import post_json
from test_docling_tasks import wait_task
from test_scan_engine import HIT, QUESTION, body, make_md, result, run, sc, start  # noqa: F401

RAG = {"chunk_size": 400, "chunk_overlap": 50, "batch": 8}


@pytest.fixture
def rg(sc):
    r = sc.put("/api/settings", json={"values": {"models.embed": "bge-m3:latest", "rag.options": RAG}})
    assert r.status_code == 200, r.text
    return sc


def rbody(c, mode, **kw):
    rag = {**RAG, **kw.pop("rag", {})}
    return {**body(c, **kw), "mode": mode, "embed_model": "bge-m3:latest", "rag": rag}


def build_index(c, mode="rag", **kw):
    r = c.post("/api/index/build", json=rbody(c, mode, **kw))
    assert r.status_code == 201, r.text
    return wait_task(c, r.json()["task"]["id"])


def search(c, mode, question=QUESTION, **kw):
    b = rbody(c, mode, **kw)
    b["question"] = question
    r = c.post("/api/search/scan", json=b)
    assert r.status_code == 201, r.text
    tid = r.json()["task"]["id"]
    return tid, wait_task(c, tid)


def n_chunks(c):
    return c.app_.state.svc.db.query_one("SELECT COUNT(*) AS n FROM chunks")["n"]


class EmbedSpy:
    def __init__(self, monkeypatch):
        self.calls: list[list[str]] = []
        orig = OllamaClient.embed
        spy = self

        async def embed(self, model, inputs, **kw):
            spy.calls.append(list(inputs))
            if getattr(spy, "fail_at", None) and len(spy.calls) == spy.fail_at:
                raise OllamaDown("down", "simulated")
            return await orig(self, model, inputs, **kw)

        monkeypatch.setattr(OllamaClient, "embed", embed)

    @property
    def chunks(self):
        return sum(len(c) for c in self.calls)


# ---------------------------------- индексация --------------------------------------------------------
def test_index_build_chunks_embeddings_and_incremental_update(rg, monkeypatch):
    spy = EmbedSpy(monkeypatch)
    v = build_index(rg)
    assert v["state"] == "done" and v["counters"]["docs"] == 3 and n_chunks(rg) > 30
    assert spy.chunks == n_chunks(rg) and v["progress"]["done"] == 3
    db = rg.app_.state.svc.db
    assert db.query_one("SELECT COUNT(*) AS n FROM chunks WHERE emb IS NULL")["n"] == 0
    assert db.query_one("SELECT COUNT(*) AS n FROM chunks_fts")["n"] == n_chunks(rg)
    # повторный запуск ничего не делает
    before = spy.chunks
    v2 = build_index(rg)
    assert v2["state"] == "done" and spy.chunks == before and v2["progress"]["done"] == 3
    # изменился один файл → пересчитывается только он
    make_md(rg.docs_dir / "beta.md", 8, {3})
    v3 = build_index(rg)
    assert 0 < spy.chunks - before < n_chunks(rg) / 2 and v3["counters"]["docs"] == 1
    # другие параметры чанков → всё устарело, пересчёт
    st = rg.post("/api/index/status", json=rbody(rg, "rag", rag={"chunk_size": 300})).json()
    assert st["index"]["fresh"] == 0 and st["index"]["stale"] == 3 and any(w["code"] == "INDEX_STALE" and w["level"] == "error" for w in st["warnings"])
    st = rg.post("/api/index/status", json=rbody(rg, "rag")).json()
    assert st["index"]["fresh"] == 3 and st["warnings"] == [] or all(w["code"] != "INDEX_STALE" for w in st["warnings"])


def test_index_words_only_needs_no_model_and_embeddings_are_added_later(rg, monkeypatch):
    spy = EmbedSpy(monkeypatch)
    v = build_index(rg, "words")
    assert v["state"] == "done" and spy.chunks == 0 and n_chunks(rg) > 30
    st = rg.post("/api/index/status", json=rbody(rg, "words")).json()["index"]
    assert st["fresh"] == 3 and not st["with_embeddings"]
    st = rg.post("/api/index/status", json=rbody(rg, "rag")).json()["index"]
    assert st["fresh"] == 0 and st["states"] == {"model": 3}                      # для RAG эмбеддингов ещё нет
    build_index(rg, "rag")
    assert spy.chunks == n_chunks(rg)                                              # чанки не пересоздавались, добавлены только векторы
    assert rg.post("/api/index/status", json=rbody(rg, "rag")).json()["index"]["fresh"] == 3


def test_index_model_change_reembeds_but_keeps_chunks(rg, monkeypatch):
    build_index(rg)
    spy = EmbedSpy(monkeypatch)
    b = rbody(rg, "rag")
    b["embed_model"] = "nomic-embed-text:latest"
    r = rg.post("/api/index/build", json=b)
    v = wait_task(rg, r.json()["task"]["id"])
    assert v["state"] == "done" and spy.chunks == n_chunks(rg)
    assert all(c.startswith("search_document: ") for call in spy.calls for c in call)       # префикс nomic подставлен автоматически
    models = rg.app_.state.svc.db.query("SELECT DISTINCT emb_model FROM index_docs")
    assert [m["emb_model"] for m in models] == ["nomic-embed-text:latest"]


def test_index_interrupted_by_ollama_down_continues_only_missing_batches(rg, monkeypatch):
    spy = EmbedSpy(monkeypatch)
    spy.fail_at = 5
    r = rg.post("/api/index/build", json=rbody(rg, "rag"))
    tid = r.json()["task"]["id"]
    v = wait_task(rg, tid)
    assert v["state"] == "interrupted" and v["error"] == "code:ollama_down"
    done = sum(len(c) for c in spy.calls[:4])
    assert rg.app_.state.svc.db.query_one("SELECT COUNT(*) AS n FROM chunks WHERE emb IS NOT NULL")["n"] == done
    spy.fail_at = None
    calls_before = spy.chunks
    assert rg.post(f"/api/tasks/{tid}/continue").status_code == 200
    v2 = wait_task(rg, tid)
    assert v2["state"] == "done" and spy.chunks - calls_before == n_chunks(rg) - done        # повторно ничего не считалось
    assert rg.post("/api/index/status", json=rbody(rg, "rag")).json()["index"]["fresh"] == 3


def test_index_clear(rg):
    build_index(rg)
    assert rg.post("/api/index/clear", json={"targets": [str(rg.docs_dir / "alpha.md")]}).json()["deleted"] == 1
    assert rg.post("/api/index/status", json=rbody(rg, "rag")).json()["index"]["fresh"] == 2
    assert rg.post("/api/index/clear", json={"all": True}).json()["overall"]["docs"] == 0 and n_chunks(rg) == 0


def test_index_warnings_chunk_too_long_and_english_only_model(rg):
    huge = rbody(rg, "rag", rag={"chunk_size": 30000, "chunk_overlap": 100})
    huge["embed_model"] = "nomic-embed-text:latest"
    w = rg.post("/api/index/status", json=huge).json()["warnings"]
    assert {x["code"] for x in w} >= {"EMBED_CHUNK_TOO_LONG", "EMBED_ENGLISH_ONLY", "INDEX_STALE"}
    ok = rg.post("/api/index/status", json=rbody(rg, "rag")).json()["warnings"]
    assert "EMBED_ENGLISH_ONLY" not in {x["code"] for x in ok}                    # bge-m3 многоязычная


# ---------------------------------- точные слова -------------------------------------------------------
def test_words_search_is_instant_needs_no_ollama_and_highlights_terms(rg):
    build_index(rg, "words")
    rg.put("/api/settings", json={"values": {"ollama.url": "http://127.0.0.1:1"}})          # Ollama недоступна — «слова» всё равно работают
    tid, v = search(rg, "words", "напряжение питания")
    assert v["state"] == "done" and v["heavy"] is False
    res = result(rg, tid)
    assert res["findings"] and res["final_text"] == "" and res["final"]["mode"] == "words"
    f = res["findings"][0]
    assert f["src"] == "fts" and f["terms"] and f["page_lo"] and "напряжение" in f["text"].lower()
    assert {x["doc"] for x in res["findings"]} == {"alpha", "gamma"} and res["stat"]["match"] == "all"
    assert result(rg, tid)["docs"] and v["counters"]["found"] == len(res["findings"])


def test_words_exact_phrases_symbols_and_match_modes(rg):
    (rg.docs_dir / "regs.md").write_text("# regs\n\n[Стр. 1]\n\nРегистр REG\\_0x1F задаёт режим. Регистр REG\\_0x20 хранит порог.\n\n"
                                         "[Стр. 2]\n\nКод ошибки E07 означает обрыв датчика.\n", encoding="utf-8")
    small = {"chunk_size": 100, "chunk_overlap": 10}
    build_index(rg, "words", scan={"glob": "regs.md"}, rag=small)

    def t(q, **kw):
        kw["rag"] = {**small, **kw.get("rag", {})}
        return [(f["page_lo"], f["page_hi"]) for f in result(rg, search(rg, "words", q, scan={"glob": "regs.md"}, **kw)[0])["findings"]]
    assert t("REG_0x1F")[0][0] == 1 and all(hi == 2 for _, hi in t("E07")) and all(hi == 2 for _, hi in t('"код ошибки"'))
    assert t("REG_0x20 E07", rag={"words_match": "all"}) == [] and len(t("REG_0x20 E07", rag={"words_match": "any"})) >= 2
    assert t("турбина") == []


def test_words_search_blocked_without_index_and_warns_when_partial(rg):
    r = rg.post("/api/search/scan", json={**rbody(rg, "words"), "question": "напряжение"})
    assert r.status_code == 409 and r.json()["detail"]["warnings"][0]["code"] == "INDEX_STALE"
    plan = rg.post("/api/search/plan", json={**rbody(rg, "words"), "question": "напряжение"}).json()
    assert plan["blocked"] and plan["index"]["fresh"] == 0
    build_index(rg, "words", scan={"glob": "alpha.md"})
    tid, v = search(rg, "words", "напряжение")                                    # индексирован 1 из 3 → предупреждение, но поиск идёт
    assert v["state"] == "done" and any(w["code"] == "INDEX_STALE" and w["level"] == "warn" for w in v["warnings"])
    assert {f["doc"] for f in result(rg, tid)["findings"]} == {"alpha"}


# ---------------------------------- RAG ----------------------------------------------------------------
def test_rag_answers_from_retrieved_chunks_with_sources_and_cites(rg):
    build_index(rg)
    tid, v = search(rg, "rag", rag={"top_k": 5})
    assert v["state"] == "done", v
    res = result(rg, tid)
    assert len(res["findings"]) == 5 and res["final_text"] and res["final"]["mode"] == "rag" and res["final"]["used"] == 5
    assert res["final_text"].startswith("Ответ (заглушка) по фрагментам")                  # заглушка увидела «Фрагменты:» и ссылки
    assert any(f["src"] in ("emb", "both") and f["score"] is not None for f in res["findings"])
    assert any(f["page_lo"] == 2 or f["page_lo"] == 9 for f in res["findings"] if f["doc"] == "alpha")
    assert res["stat"]["top_k"] == 5 and [d["name"] for d in res["docs"]]
    assert rg.get("/api/system/memory").json()["ollama_models"] == []                       # модели выгружены


def test_rag_no_llm_returns_fragments_only(rg):
    build_index(rg)
    tid, v = search(rg, "rag", rag={"no_llm": True, "top_k": 4}, llm="")
    res = result(rg, tid)
    assert v["state"] == "done" and len(res["findings"]) == 4 and res["final_text"] == "" and res["final"]["llm"] is False


def test_rag_keyword_fusion_finds_exact_symbol_that_embeddings_miss(rg):
    (rg.docs_dir / "regs.md").write_text("# regs\n\n[Стр. 7]\n\nКод ошибки ZX9Q-77 означает перегрев силового каскада.\n", encoding="utf-8")
    build_index(rg, scan={"glob": "regs.md"})
    tid, v = search(rg, "rag", "что значит ZX9Q-77", rag={"top_k": 1, "use_fts": True}, scan={"glob": "regs.md"})
    f = result(rg, tid)["findings"][0]
    assert f["src"] in ("fts", "both") and "ZX9Q" in f["text"] and f["page_lo"] == 7 and "zx9q" in [t.lower() for t in f["terms"]]


def test_rag_neighbors_and_threshold(rg):
    build_index(rg)
    tid, v = search(rg, "rag", rag={"top_k": 2, "neighbors": 1})
    assert len(result(rg, tid)["findings"]) > 2 and any(f["src"] == "neighbor" for f in result(rg, tid)["findings"])
    tid, v = search(rg, "rag", "вообще ничего общего", rag={"top_k": 5, "threshold": 0.99, "use_fts": False})
    res = result(rg, tid)
    assert v["state"] == "done" and res["findings"] == [] and res["final_text"] == ""


def test_rag_context_budget_drops_least_relevant_chunks_with_warning(rg):
    build_index(rg)
    tid, v = search(rg, "rag", rag={"top_k": 40}, params={"num_ctx": 1024, "temperature": 0.1, "num_predict": 100},
                    scan={"final_num_predict": 100})
    res = result(rg, tid)
    assert v["state"] == "done" and any(w["code"] == "RAG_CONTEXT_CLIPPED" for w in v["warnings"])
    assert res["final"]["used"] < res["final"]["retrieved"] == 40 and len(res["findings"]) == 40        # показываем все найденные, в модель ушла часть


def test_rag_blocked_without_embeddings_or_embed_model(rg):
    r = rg.post("/api/search/scan", json={**rbody(rg, "rag"), "question": "напряжение"})
    assert r.status_code == 409 and any(w["code"] == "INDEX_STALE" for w in r.json()["detail"]["warnings"])
    b = rbody(rg, "rag")
    b["embed_model"] = ""
    r = rg.post("/api/search/scan", json=b)
    assert r.status_code == 409 and any(w["code"] == "EMBED_MODEL_NOT_SET" for w in r.json()["detail"]["warnings"])


# ---------------------------------- гибрид -------------------------------------------------------------
def test_hybrid_reads_only_selected_windows_and_reports_savings(rg):
    build_index(rg)
    full_tid, full = run(rg)
    tid, v = search(rg, "hybrid", rag={"hybrid_top_k": 4})
    res = result(rg, tid)
    assert v["state"] == "done", v
    assert 0 < v["progress"]["total"] < full["progress"]["total"]                                # окон меньше, чем в полном скане
    st = res["stat"]["hybrid"]
    assert st["selected"] == v["progress"]["total"] and st["possible"] >= full["progress"]["total"] - 3
    assert {f["doc"] for f in res["findings"]} <= {"alpha", "gamma"} and res["findings"] and res["final_text"]
    assert any(f["page_lo"] <= 2 <= f["page_hi"] for f in res["findings"] if f["doc"] == "alpha")      # нужные места попали в отбор
    assert res["final"]["calls"] == 1


def test_hybrid_windows_never_exceed_window_size_and_cover_hit_chunks(rg):
    build_index(rg)
    tid, v = search(rg, "hybrid", rag={"hybrid_top_k": 30}, scan={"window_size": 900, "overlap": 100})
    rows = rg.app_.state.svc.db.query("SELECT start, end FROM scan_windows WHERE task_id=?", (tid,))
    assert rows and all(r["end"] - r["start"] <= 900 for r in rows)
    spans = sorted((r["start"], r["end"]) for r in rows)
    assert spans == sorted(set(spans))


def test_hybrid_preview_and_plan(rg):
    build_index(rg)
    b = {**rbody(rg, "hybrid", rag={"hybrid_top_k": 3}), "question": QUESTION}
    p = rg.post("/api/search/preview", json=b).json()
    assert 0 < p["selected"] <= 3 + 2 and p["possible"] > p["selected"] and 0 < p["savings_pct"] <= 100 and p["indexed_docs"] == 3
    assert rg.get("/api/system/memory").json()["ollama_models"] == []
    plan = rg.post("/api/search/plan", json=b).json()
    assert plan["mode"] == "hybrid" and plan["index"]["fresh"] == 3 and not plan["blocked"]
    assert rg.post("/api/search/preview", json={**b, "question": ""}).status_code == 422
    rg.post("/api/index/clear", json={"all": True})
    assert rg.post("/api/search/preview", json=b).status_code == 409


def test_hybrid_max_windows_cap_and_empty_selection_warnings(rg):
    build_index(rg)
    tid, v = search(rg, "hybrid", rag={"hybrid_top_k": 30, "max_windows": 2}, scan={"window_size": 500, "overlap": 50})
    assert v["progress"]["total"] == 2 and any(w["code"] == "HYBRID_CAPPED" for w in v["warnings"])
    tid, v = search(rg, "hybrid", "вообще ничего общего", rag={"hybrid_top_k": 3, "threshold": 0.999, "use_fts": False})
    assert v["state"] == "done" and any(w["code"] == "HYBRID_EMPTY" for w in v["warnings"]) and result(rg, tid)["findings"] == []


def test_hybrid_continue_does_not_redo_selection_and_windows(rg, monkeypatch):
    build_index(rg)
    calls = {"n": 0, "down": True}
    orig = OllamaClient.chat

    async def flaky(self, model, messages, **kw):
        calls["n"] += 1
        if calls["down"] and calls["n"] == 4:
            raise OllamaDown("down", "simulated")
        return await orig(self, model, messages, **kw)

    spy = EmbedSpy(monkeypatch)
    monkeypatch.setattr(OllamaClient, "chat", flaky)
    b = {**rbody(rg, "hybrid", rag={"hybrid_top_k": 10}, scan={"window_size": 600, "overlap": 50}), "question": QUESTION}
    tid = rg.post("/api/search/scan", json=b).json()["task"]["id"]
    v = wait_task(rg, tid)
    assert v["state"] == "interrupted"
    q_embeds = len(spy.calls)
    calls["down"] = False
    rg.post(f"/api/tasks/{tid}/continue")
    v2 = wait_task(rg, tid)
    assert v2["state"] == "done" and len(spy.calls) == q_embeds                                  # отбор не пересчитывался
    clean, cv = search(rg, "hybrid", rag={"hybrid_top_k": 10}, scan={"window_size": 600, "overlap": 50})
    assert [(f["doc"], f["page_lo"]) for f in result(rg, tid)["findings"]] == [(f["doc"], f["page_lo"]) for f in result(rg, clean)["findings"]]


def test_hybrid_error_retry_uses_stored_windows(rg):
    build_index(rg)
    post_json(f"{rg.fake}/__control", {"error_rate": 0.5, "seed": 3})
    tid, v = search(rg, "hybrid", rag={"hybrid_top_k": 12}, scan={"window_size": 600, "overlap": 50})
    failed = len(result(rg, tid)["windows"]["errors"])
    post_json(f"{rg.fake}/__control", {"error_rate": 0.0})
    assert failed > 0
    r = rg.post(f"/api/search/{tid}/retry", json={"kind": "errors"})
    v2 = wait_task(rg, r.json()["task"]["id"])
    assert v2["state"] == "done" and v2["progress"]["total"] == failed and not result(rg, v2["id"])["windows"]["errors"]
    clean, _ = search(rg, "hybrid", rag={"hybrid_top_k": 12}, scan={"window_size": 600, "overlap": 50})
    assert [(f["doc"], f["page_lo"]) for f in result(rg, v2["id"])["findings"]] == [(f["doc"], f["page_lo"]) for f in result(rg, clean)["findings"]]


def test_expand_hybrid_to_full_scan(rg):
    build_index(rg)
    tid, v = search(rg, "hybrid", rag={"hybrid_top_k": 3})
    r = rg.post(f"/api/search/{tid}/expand")
    assert r.status_code == 201
    v2 = wait_task(rg, r.json()["task"]["id"])
    assert v2["state"] == "done" and v2["params"]["mode"] == "scan" and v2["progress"]["total"] > v["progress"]["total"]


def test_modes_are_validated_and_remembered(rg):
    assert rg.post("/api/search/scan", json={**rbody(rg, "bogus"), "question": "q"}).status_code == 422
    build_index(rg, "words")
    search(rg, "words", "напряжение")
    vals = rg.get("/api/settings").json()["values"]
    assert vals["search.mode"] == "words" and vals["rag.options"]["chunk_size"] == 400
    assert rg.get("/api/search/options").json()["rag"]["defaults"]["top_k"] == 8


# ---------------------------------- сравнение режимов: что пропустил бы гибрид -----------------------------------
def test_hybrid_recall_counts_scan_findings_that_the_hybrid_selection_would_miss(rg):
    from app.api.search_api import hybrid_recall_report
    tid, v = run(rg)
    assert v["state"] == "done" and result(rg, tid)["findings"]
    assert rg.post(f"/api/search/{tid}/hybrid-recall").status_code == 409            # индекс ещё не построен
    build_index(rg)
    rep = rg.post(f"/api/search/{tid}/hybrid-recall").json()
    assert rep["found_windows"] > 0 and rep["covered"] + len(rep["missed"]) == rep["found_windows"]
    assert 0 <= rep["recall_pct"] <= 100 and rep["selected"] > 0 and rep["possible"] >= rep["selected"] and rep["indexed_docs"] == 3
    # чистая часть: центр окна внутри выбранного места → найдено, иначе пропущено
    finds = [{"doc_idx": 0, "idx": 0, "doc": "a.md", "md_path": "/a.md", "where": "стр. 1", "text": "x"},
             {"doc_idx": 0, "idx": 1, "doc": "a.md", "md_path": "/a.md", "where": "стр. 2", "text": "y"}]
    wins = {(0, 0): {"start": 0, "end": 100}, (0, 1): {"start": 1000, "end": 1100}}
    out = hybrid_recall_report(finds, wins, {0: {"md_path": "/a.md"}}, {"/a.md": [(0, 200, 0.9)]})
    assert out["found_windows"] == 2 and out["covered"] == 1 and out["recall_pct"] == 50 and out["missed"][0]["where"] == "стр. 2"
    assert hybrid_recall_report([], {}, {}, {})["recall_pct"] is None


def test_hybrid_recall_rejects_non_scan_runs_and_missing_embedding_model(rg):
    build_index(rg, "words")
    tid, _ = search(rg, "words")
    assert rg.post(f"/api/search/{tid}/hybrid-recall").status_code == 422
    rg.put("/api/settings", json={"values": {"models.embed": ""}})
    stid, _ = run(rg)
    assert rg.post(f"/api/search/{stid}/hybrid-recall").status_code == 422


# ---------------------------------- HyDE и переранжирование в задачах поиска ------------------------------------
def test_rag_with_hyde_and_rerank_calls_the_model_before_answering(rg, monkeypatch):
    build_index(rg)
    calls = []
    orig = OllamaClient.chat

    async def chat(self, model, messages, **kw):
        sys_prompt = messages[0]["content"]
        calls.append(sys_prompt[:20])
        if "JSON-списком" in sys_prompt:                                   # запрос переоценки
            n = messages[1]["content"].count("\n[") + 1
            from app.ollama.client import ChatResult
            return ChatResult(str(list(range(n, 0, -1))))                 # первый чанк лучше всех
        return await orig(self, model, messages, **kw)
    monkeypatch.setattr(OllamaClient, "chat", chat)
    tid, v = search(rg, "rag", rag={"hyde": True, "rerank": True, "rerank_pool": 12, "top_k": 4})
    assert v["state"] == "done", v
    assert any(c.startswith("Ты помогаешь искать") for c in calls) and any(c.startswith("Ты оцениваешь") for c in calls)
    assert 0 < len(result(rg, tid)["findings"]) <= 4


def test_hybrid_selection_applies_hyde_and_rerank_only_when_enabled(rg, monkeypatch):
    build_index(rg)
    seen = []
    orig = OllamaClient.chat

    async def chat(self, model, messages, **kw):
        seen.append(messages[0]["content"][:20])
        return await orig(self, model, messages, **kw)
    monkeypatch.setattr(OllamaClient, "chat", chat)
    search(rg, "hybrid")
    plain = [c for c in seen if c.startswith(("Ты помогаешь", "Ты оцениваешь"))]
    assert plain == []
    seen.clear()
    search(rg, "hybrid", rag={"hyde": True, "rerank": True})
    assert any(c.startswith("Ты помогаешь") for c in seen) and any(c.startswith("Ты оцениваешь") for c in seen)


def test_rag_options_validate_the_new_keys():
    from app.rag import options as RO
    d = RO.validate({"hyde": True, "rerank": True, "rerank_pool": 30, "rerank_model": " qwen3:8b "})
    assert d["hyde"] and d["rerank"] and d["rerank_pool"] == 30 and d["rerank_model"] == "qwen3:8b"
    for bad in ({"hyde": "yes"}, {"rerank_pool": 2}, {"rerank_pool": 500}):
        with pytest.raises(RO.RagOptionError):
            RO.validate(bad)
