"""Сравнение двух моделей — выборка окон, прогоны A и B, метрики, согласие, «использовать как итог», продолжение, экспорт."""
from __future__ import annotations

import pytest

from app.ollama.client import OllamaClient, OllamaDown
from app.scan import compare as CMP
from conftest import post_json
from test_docling_tasks import wait_task
from test_scan_engine import QUESTION, body, make_md, result, run, sc, start  # noqa: F401


def cbody(c, **kw):
    cmp = {"sample_mode": "all", "n": 20, "seed": 1, **kw.pop("compare", {})}
    llm_b = kw.pop("llm_b", "gemma3:12b")
    return {**body(c, **kw), "llm_b": llm_b, "compare": cmp}


def compare(c, **kw):
    r = c.post("/api/search/compare", json=cbody(c, **kw))
    assert r.status_code == 201, r.text
    tid = r.json()["task"]["id"]
    return tid, wait_task(c, tid)


def report(c, tid):
    r = c.get(f"/api/search/{tid}/compare")
    assert r.status_code == 200, r.text
    return r.json()


# ---------------------------------- чистые части ------------------------------------------------------------
def test_choose_sample_modes_are_deterministic_and_ordered():
    cand = [(d, i) for d in range(3) for i in range(10)]
    assert CMP.choose_sample(cand, "all", 5, 1) == sorted(cand)
    assert CMP.choose_sample(cand, "first", 4, 1) == [(0, 0), (0, 1), (0, 2), (0, 3)]
    a = CMP.choose_sample(cand, "random", 7, 42)
    assert a == CMP.choose_sample(cand, "random", 7, 42) and a == sorted(a) and len(set(a)) == 7
    assert a != CMP.choose_sample(cand, "random", 7, 43)
    assert CMP.choose_sample(cand, "random", 100, 1) == sorted(cand)                  # N больше числа окон — все


def test_compare_options_validation():
    d = CMP.validate({})
    assert d == {"sample_mode": "random", "n": 20, "seed": 1, "unload_between": True, "final": True, "params_b": {}, "extra": []}
    for bad in ({"n": 0}, {"sample_mode": "last"}, {"unload_between": "yes"}, {"seed": -1}, {"n": 1.5}):
        with pytest.raises(CMP.CompareOptionError):
            CMP.validate(bad)


# ---------------------------------- прогоны -----------------------------------------------------------------
def test_compare_reads_same_windows_with_both_models_and_reports_metrics(sc):
    tid, v = compare(sc)
    assert v["state"] == "done", v
    rep = report(sc, tid)
    ag, m = rep["agreement"], rep["metrics"]
    assert ag["total"] == len(rep["windows"]) == v["progress"]["total"] / 2
    assert v["progress"]["done"] == v["progress"]["total"]
    assert m["A"]["model"] == "qwen3:8b" and m["B"]["model"] == "gemma3:12b"
    # заглушка отвечает одинаково → модели полностью согласны
    assert ag["only_a"] == ag["only_b"] == 0 and ag["both"] > 0 and ag["disagree_pct"] == 0 and ag["avg_similarity"] == 1.0
    assert m["A"]["found"] == m["B"]["found"] == ag["both"] and m["A"]["windows"] == m["B"]["windows"] == ag["total"]
    assert m["A"]["tokens_per_s"] is not None and m["A"]["seconds"] > 0 and m["A"]["verified_pct"] == 100
    assert m["A"]["final_text"].startswith("Итог (заглушка)") and m["B"]["final_text"]
    w = next(x for x in rep["windows"] if x["cls"] == "both")
    assert w["A"]["text"] == w["B"]["text"] and w["similarity"] == 1.0 and w["doc"] in ("alpha", "gamma") and w["where"].startswith("стр.")
    # границы окон одинаковые у обеих сторон
    db = sc.app_.state.svc.db
    a = db.query("SELECT doc_idx, idx, start, end FROM scan_windows WHERE task_id=? ORDER BY doc_idx, idx", (f"{tid}:A",))
    b = db.query("SELECT doc_idx, idx, start, end FROM scan_windows WHERE task_id=? ORDER BY doc_idx, idx", (f"{tid}:B",))
    assert a == b and a
    assert v["counters"]["found_A"] == v["counters"]["found_B"] == m["A"]["found"]


def test_compare_sample_first_n_and_random_seed(sc):
    tid, v = compare(sc, compare={"sample_mode": "first", "n": 3})
    rep = report(sc, tid)
    assert [(w["doc_idx"], w["idx"]) for w in rep["windows"]] == [(0, 0), (0, 1), (0, 2)] and v["progress"]["total"] == 6
    t1, _ = compare(sc, compare={"sample_mode": "random", "n": 4, "seed": 5})
    t2, _ = compare(sc, compare={"sample_mode": "random", "n": 4, "seed": 5})
    keys = lambda t: [(w["doc_idx"], w["idx"]) for w in report(sc, t)["windows"]]
    assert keys(t1) == keys(t2) and len(keys(t1)) == 4


def test_models_disagree_only_a_only_b_both(sc, monkeypatch):
    """Модель B «не видит» часть находок: окна, где нашла только A, отличаются от тех, где обе."""
    orig = OllamaClient.chat

    async def chat(self, model, messages, **kw):
        res = await orig(self, model, messages, **kw)
        if model == "gemma3:12b" and "страниц" in messages[-1]["content"] and "на странице 2 " in messages[-1]["content"]:
            res.content = "НЕТ"                                           # B пропускает окна со страницей 2
        if model == "qwen3:8b" and "на странице 9 " in messages[-1]["content"]:
            res.content = "НЕТ"                                           # A пропускает окна со страницей 9
        return res

    monkeypatch.setattr(OllamaClient, "chat", chat)
    tid, v = compare(sc, scan={"window_size": 500, "overlap": 50})
    rep = report(sc, tid)
    ag = rep["agreement"]
    assert ag["only_a"] >= 1 and ag["only_b"] >= 1 and ag["both"] >= 1 and ag["disagree_pct"] > 0
    assert {w["cls"] for w in rep["windows"]} >= {"only_a", "only_b", "both"}
    assert rep["metrics"]["A"]["found"] == ag["both"] + ag["only_a"] and rep["metrics"]["B"]["found"] == ag["both"] + ag["only_b"]


def test_models_run_sequentially_with_unload_between(sc, monkeypatch):
    events = []
    orig_chat, orig_unload = OllamaClient.chat, OllamaClient.unload

    async def chat(self, model, messages, **kw):
        if not events or events[-1] != ("chat", model):
            events.append(("chat", model))
        return await orig_chat(self, model, messages, **kw)

    async def unload(self, model):
        events.append(("unload", model))
        return await orig_unload(self, model)

    monkeypatch.setattr(OllamaClient, "chat", chat)
    monkeypatch.setattr(OllamaClient, "unload", unload)
    tid, v = compare(sc)
    seq = [e for e in events if e[0] == "chat" or e == ("unload", "qwen3:8b")]
    # A читает (калибровка и окна), A выгружается, только потом читает B
    first_b = next(i for i, e in enumerate(seq) if e == ("chat", "gemma3:12b"))
    assert ("unload", "qwen3:8b") in seq[:first_b] and all(e == ("chat", "qwen3:8b") or e[0] == "unload" for e in seq[:first_b])
    assert all(e != ("chat", "qwen3:8b") for e in seq[first_b:])


def test_unload_between_can_be_disabled_and_final_step_skipped(sc):
    tid, v = compare(sc, compare={"unload_between": False, "final": False})
    rep = report(sc, tid)
    assert v["state"] == "done" and rep["metrics"]["A"]["final_text"] == "" and rep["metrics"]["B"]["final_text"] == ""
    assert rep["metrics"]["A"]["final_seconds"] is None


def test_truncation_and_errors_are_counted_per_side(sc, monkeypatch):
    orig = OllamaClient.chat
    from app.ollama.client import OllamaError

    async def chat(self, model, messages, **kw):
        if model == "gemma3:12b" and "Фрагмент документа" in messages[-1]["content"] and "beta" in messages[-1]["content"]:
            raise OllamaError("boom", "simulated")
        return await orig(self, model, messages, **kw)

    monkeypatch.setattr(OllamaClient, "chat", chat)
    monkeypatch.setattr("app.scan.engine.RETRY_PAUSE_S", 0.0)
    tid, v = compare(sc)
    rep = report(sc, tid)
    assert rep["metrics"]["B"]["errors"] > 0 and rep["metrics"]["A"]["errors"] == 0
    assert rep["agreement"]["error"] == rep["metrics"]["B"]["errors"] and v["state"] == "done"
    assert any(w["params"].get("side") == "B" for w in v["warnings"]) or v["errors"]


def test_interrupt_and_continue_reads_the_same_sample_without_repeats(sc, monkeypatch):
    calls = {"n": 0, "down": True}
    orig = OllamaClient.chat

    async def flaky(self, model, messages, **kw):
        calls["n"] += 1
        if calls["down"] and model == "gemma3:12b":
            calls["down"] = False
            raise OllamaDown("down", "simulated")
        return await orig(self, model, messages, **kw)

    monkeypatch.setattr(OllamaClient, "chat", flaky)
    r = sc.post("/api/search/compare", json=cbody(sc, compare={"sample_mode": "random", "n": 6, "seed": 3}))
    tid = r.json()["task"]["id"]
    v = wait_task(sc, tid)
    assert v["state"] == "interrupted" and v["error"] == "code:ollama_down"
    before = calls["n"]
    sample_before = [(w["doc_idx"], w["idx"]) for w in report(sc, tid)["windows"]]
    assert sc.post(f"/api/tasks/{tid}/continue").status_code == 200
    v2 = wait_task(sc, tid)
    assert v2["state"] == "done" and v2["progress"]["done"] == v2["progress"]["total"] == 12
    rep = report(sc, tid)
    assert len(rep["windows"]) == 6 and all(w["A"] and w["B"] for w in rep["windows"])
    assert {(w["doc_idx"], w["idx"]) for w in rep["windows"]} >= set(sample_before)
    # сторона A повторно не читалась (её окна готовы): после продолжения вызовов для A нет, кроме итога
    a_rows = sc.app_.state.svc.db.query_one("SELECT COUNT(*) AS n FROM scan_windows WHERE task_id=?", (f"{tid}:A",))["n"]
    assert a_rows == 6 and calls["n"] - before >= 6


def test_use_side_as_final_result_and_export(sc):
    tid, v = compare(sc)
    rep = report(sc, tid)
    r = sc.post(f"/api/search/{tid}/compare/use", json={"side": "B"})
    assert r.status_code == 200 and r.json()["used"] == "B" and r.json()["model"] == "gemma3:12b"
    res = result(sc, tid)
    assert res["final_text"] == rep["metrics"]["B"]["final_text"] and len(res["findings"]) == rep["metrics"]["B"]["found"]
    assert res["final"]["used"] == "B" and {f["model"] for f in res["findings"]} == {"gemma3:12b"}
    assert report(sc, tid)["used"] == "B"
    sc.post(f"/api/search/{tid}/compare/use", json={"side": "A"})                            # можно передумать
    assert result(sc, tid)["final"]["used"] == "A" and len(result(sc, tid)["findings"]) == rep["metrics"]["A"]["found"]
    assert sc.post(f"/api/search/{tid}/compare/use", json={"side": "C"}).status_code == 422
    ex = sc.get(f"/api/search/{tid}/compare/export").json()
    assert ex["filename"].endswith(".md") and "qwen3:8b" in ex["text"] and "gemma3:12b" in ex["text"] and "Итог A" in ex["text"]
    assert "| Метрика | A | B |" in ex["text"] and "Согласие по окнам" in ex["text"]


def test_compare_hybrid_uses_selected_windows(sc):
    sc.put("/api/settings", json={"values": {"models.embed": "bge-m3:latest"}})
    b = {**cbody(sc, scan={"window_size": 600, "overlap": 50}, compare={"sample_mode": "all"}), "mode": "hybrid", "embed_model": "bge-m3:latest",
         "rag": {"chunk_size": 400, "chunk_overlap": 50, "hybrid_top_k": 4}}
    r = sc.post("/api/index/build", json={**b, "mode": "rag"})
    assert wait_task(sc, r.json()["task"]["id"])["state"] == "done"
    r = sc.post("/api/search/compare", json=b)
    assert r.status_code == 201, r.text
    v = wait_task(sc, r.json()["task"]["id"])
    rep = report(sc, v["id"])
    full, fv = run(sc, scan={"window_size": 600, "overlap": 50})
    assert v["state"] == "done" and 0 < rep["agreement"]["total"] < fv["progress"]["total"]


# ---------------------------------- API ----------------------------------------------------------------------
def test_compare_validation_and_plan(sc):
    assert sc.post("/api/search/compare", json={**cbody(sc), "llm_b": "qwen3:8b"}).json()["detail"]["code"] == "same_model"
    assert sc.post("/api/search/compare", json={**cbody(sc), "llm_b": ""}).json()["detail"]["code"] == "no_model"
    assert sc.post("/api/search/compare", json={**cbody(sc), "mode": "rag"}).json()["detail"]["code"] == "compare_mode"
    assert sc.post("/api/search/compare", json={**cbody(sc), "question": " "}).json()["detail"]["code"] == "no_question"
    assert sc.post("/api/search/compare", json={**cbody(sc), "compare": {"n": 0}}).status_code == 422
    r = sc.post("/api/search/compare", json={**cbody(sc), "llm_b": "нет-такой:1b"})
    assert r.status_code == 409 and any(w["code"] == "MODEL_MISSING" for w in r.json()["detail"]["warnings"])
    assert sc.get("/api/tasks").json()["tasks"] == []
    p = sc.post("/api/search/plan", json=cbody(sc, compare={"sample_mode": "first", "n": 4})).json()
    assert p["compare"]["n"] == 4 and p["compare"]["n_all"] == p["windows"] and not p["blocked"] and p["compare"]["est_seconds"] is None
    assert "same_model" in sc.post("/api/search/plan", json={**cbody(sc), "llm_b": "qwen3:8b"}).json()["reasons"]
    assert "no_model_b" in sc.post("/api/search/plan", json={**cbody(sc), "llm_b": ""}).json()["reasons"]


def test_plan_estimates_a_plus_b_from_history(sc):
    run(sc)                                                                                      # история для qwen3:8b
    run(sc, llm="gemma3:12b")                                                                    # и для gemma3:12b
    p = sc.post("/api/search/plan", json=cbody(sc, compare={"sample_mode": "first", "n": 5})).json()["compare"]
    assert p["rate_a"] and p["rate_b"] and abs(p["est_seconds"] - (p["est_a"] + p["est_b"])) < 1e-9 and p["n"] == 5


def test_settings_remember_second_model_and_options(sc):
    compare(sc, compare={"sample_mode": "first", "n": 2})
    v = sc.get("/api/settings").json()["values"]
    assert v["models.llm_b"] == "gemma3:12b" and v["compare.options"]["n"] == 2
    o = sc.get("/api/search/options").json()["compare"]
    assert o["values"]["sample_mode"] == "first" and o["llm_b"] == "gemma3:12b" and o["defaults"]["n"] == 20


def test_generic_retry_restarts_the_whole_comparison(sc):
    tid, v = compare(sc, compare={"sample_mode": "first", "n": 2})
    r = sc.post(f"/api/tasks/{tid}/retry")
    v2 = wait_task(sc, r.json()["task"]["id"])
    assert v2["state"] == "done" and v2["progress"]["total"] == 4


# ---------------------------------- больше двух сторон и сравнение настроек одной модели -----------------------
def test_compare_options_accept_parameter_overrides_and_extra_sides():
    d = CMP.validate({"params_b": {"temperature": 0.5}, "extra": [{"llm": "m3", "params": {"num_ctx": 4096}}]})
    assert d["params_b"] == {"temperature": 0.5} and d["extra"] == [{"llm": "m3", "params": {"num_ctx": 4096}}]
    for bad in ({"params_b": {"temperature": "hot"}}, {"params_b": 5}, {"extra": "x"}, {"extra": [{"llm": "a"}] * 3}):
        with pytest.raises(CMP.CompareOptionError):
            CMP.validate(bad)
    sides = CMP.build_sides("a", "b", d)
    assert [s["label"] for s in sides] == ["A", "B", "C"] and sides[1]["params"] == {"temperature": 0.5}
    assert CMP.duplicate_sides(CMP.build_sides("a", "a", CMP.validate({}))) and not CMP.duplicate_sides(CMP.build_sides("a", "a", d))


def test_compare_settings_of_one_model_is_allowed_and_applies_overrides(sc):
    tid, v = compare(sc, llm_b="qwen3:8b", compare={"params_b": {"temperature": 0.7}})
    assert v["state"] == "done", v
    rep = report(sc, tid)
    assert rep["labels"] == ["A", "B"] and rep["metrics"]["A"]["model"] == rep["metrics"]["B"]["model"] == "qwen3:8b"
    assert rep["sides"][1]["params"] == {"temperature": 0.7}


def test_comparing_a_model_with_itself_and_equal_settings_is_rejected(sc):
    r = sc.post("/api/search/compare", json=cbody(sc, llm_b="qwen3:8b"))
    assert r.status_code == 422 and r.json()["detail"]["code"] == "same_model"


def test_three_sides_are_read_in_turn_and_reported_with_pairwise_agreement(sc):
    tid, v = compare(sc, compare={"extra": [{"llm": "qwen3:8b", "params": {"temperature": 0.3}}]})
    assert v["state"] == "done", v
    rep = report(sc, tid)
    assert rep["labels"] == ["A", "B", "C"] and rep["classes"] == ["all", "some", "none", "error"]
    assert set(rep["metrics"]) == {"A", "B", "C"} and rep["metrics"]["C"]["model"] == "qwen3:8b"
    assert v["progress"]["total"] == 3 * rep["agreement"]["total"] and v["progress"]["done"] == v["progress"]["total"]
    assert rep["agreement"]["all"] > 0 and rep["agreement"]["some"] == 0 and rep["agreement"]["disagree_pct"] == 0
    assert [(p["a"], p["b"]) for p in rep["pairs"]] == [("A", "B"), ("A", "C"), ("B", "C")] and all(p["agree_pct"] == 100 for p in rep["pairs"])
    assert all(w["C"] is not None for w in rep["windows"])
    assert sc.post(f"/api/search/{tid}/compare/use", json={"side": "C"}).json()["model"] == "qwen3:8b"
    md = sc.get(f"/api/search/{tid}/compare/export").json()["text"]
    assert "| Метрика | A | B | C |" in md and "| A — B |" in md and "## Итог C (qwen3:8b)" in md


def test_three_side_export_to_excel_has_a_column_per_side(sc):
    from openpyxl import load_workbook
    tid, _ = compare(sc, compare={"extra": [{"llm": "qwen3:8b", "params": {"temperature": 0.3}}], "sample_mode": "first", "n": 2})
    wb = load_workbook(sc.post(f"/api/export/{tid}", json={"format": "xlsx"}).json()["path"])
    assert [c.value for c in wb["Метрики"][1]] == ["Метрика", "A", "B", "C"] and "Итог A-B-C" in wb.sheetnames
