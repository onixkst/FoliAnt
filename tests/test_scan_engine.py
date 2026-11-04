"""M3: задача полного скана на заглушке Ollama — результаты, эквивалентность скрипту, усечение, ошибки, продолжение, итог."""
from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

import pytest

from app.ollama.client import OllamaClient, OllamaDown
from app.scan import final as FIN, windows as W
from conftest import DATA, ROOT, post_json
from test_docling_tasks import wait_task

HIT = "Напряжение питания узла равно 5 В на странице {p} при номинальном режиме работы."
FILLER = "Описание интерфейса шины и порядок обмена кадрами между модулями на странице {p}, строка {i}."
QUESTION = "Какое напряжение питания?"


def make_md(path: Path, pages: int, hits: set[int], lines: int = 6, title: str | None = None) -> None:
    out = [f"# {title or path.stem}\n"]
    for p in range(1, pages + 1):
        out.append(f"\n[Стр. {p}]\n")
        for i in range(lines):
            out.append("\n" + (HIT.format(p=p) if p in hits and i == 2 else FILLER.format(p=p, i=i)) + "\n")
    path.write_text("".join(out), encoding="utf-8")


@pytest.fixture
def sc(client, tmp_path, fake_ollama, monkeypatch):
    """Приложение + заглушка Ollama + папка с .md (кириллица в пути); модель выбрана."""
    monkeypatch.setattr("app.scan.engine.RETRY_PAUSE_S", 0.0)
    docs = tmp_path / "Документы md"
    (docs / "вложенная").mkdir(parents=True)
    make_md(docs / "alpha.md", 12, {2, 9})
    make_md(docs / "beta.md", 8, set())
    make_md(docs / "вложенная" / "gamma.md", 10, {4}, lines=8)
    r = client.put("/api/settings", json={"values": {"ollama.url": fake_ollama, "models.llm": "qwen3:8b"}})
    assert r.status_code == 200, r.text
    client.docs_dir, client.fake = docs, fake_ollama
    return client


def body(c, **kw):
    scan = {"window_size": 1500, "overlap": 200, "answer_lang": "off", **kw.pop("scan", {})}
    return {"question": QUESTION, "targets": [str(c.docs_dir)], "llm": "qwen3:8b", "scan": scan, **kw}


def start(c, **kw):
    r = c.post("/api/search/scan", json=body(c, **kw))
    assert r.status_code == 201, r.text
    return r.json()["task"]["id"]


def run(c, **kw):
    tid = start(c, **kw)
    return tid, wait_task(c, tid)


def result(c, tid):
    return c.get(f"/api/search/{tid}/result").json()


def expected_windows(docs: Path, size: int, overlap: int) -> dict[str, list[tuple[int, int]]]:
    return {str(f): list(W.windows(f.read_text(encoding="utf-8"), size, overlap)) for f in sorted(docs.rglob("*.md"))}


# ------------------------------------------------------------------------------------------------
def test_scan_end_to_end_finds_pages_and_builds_final_answer(sc):
    tid, v = run(sc)
    assert v["state"] == "done", v
    res = result(sc, tid)
    exp = expected_windows(sc.docs_dir, 1500, 200)
    assert res["windows"]["windows_done"] == sum(len(w) for w in exp.values())      # окон столько же, сколько у скрипта
    assert v["progress"]["done"] == v["progress"]["total"] == sum(len(w) for w in exp.values())
    docs = {f["doc"] for f in res["findings"]}
    assert docs == {"alpha", "gamma"} and res["findings"]
    def covers(doc, page):
        return any(f["doc"] == doc and f["page_lo"] <= page <= f["page_hi"] for f in res["findings"])
    assert covers("alpha", 2) and covers("alpha", 9) and covers("gamma", 4)
    assert all(f["where"].startswith("стр. ") and f["model"] == "qwen3:8b" for f in res["findings"])
    assert res["final_text"].startswith("Итог (заглушка)") and res["has_result"] and res["question"] == QUESTION
    assert res["final"]["calls"] == 1 and not res["final"]["two_stage"]
    assert v["counters"]["found"] == len(res["findings"])
    assert sc.get(f"/api/tasks/{tid}").json()["task"]["title"] == QUESTION
    assert all(q["status"] == "ok" for f in res["findings"] for q in f["quotes"]) and v["counters"]["quotes_ok"] > 0
    assert {d["name"] for d in res["docs"]} == {"alpha", "beta", "gamma"}


def test_scan_matches_reference_script_findings_and_final_answer(sc, tmp_path):
    """Сбалансированный пресет воспроизводит scan_all.py: те же находки (документ, страницы, текст) и тот же итог."""
    src = (ROOT / "reference" / "scan_all.py").read_text(encoding="utf-8").replace("http://127.0.0.1:11434", sc.fake)
    script = tmp_path / "scan_ref.py"
    script.write_text(src, encoding="utf-8")
    work = tmp_path / "work"
    work.mkdir()
    out = subprocess.run([sys.executable, str(script), str(sc.docs_dir), QUESTION, "--model", "qwen3:8b", "--window", "1500",
                          "--overlap", "200", "--ctx", "8192"], capture_output=True, text=True, cwd=work, timeout=120)
    assert out.returncode == 0, out.stderr
    ref_md = (work / "scan_result.md").read_text(encoding="utf-8")
    ref_final, ref_found = ref_md.split("\n\n---\n\n", 1)
    ref_final = ref_final.split("\n\n", 1)[1]
    tid, v = run(sc, params={"num_ctx": 8192, "temperature": 0.1, "num_predict": 1200}, scan={"overlap": 200})
    res = result(sc, tid)
    mine = "\n\n".join(FIN.format_finding(f["doc"], f["where"], f["text"]) for f in res["findings"])
    assert mine == ref_found.strip()
    assert res["final_text"] == ref_final.strip()


def test_first_option_stops_at_first_finding_per_file(sc):
    tid, v = run(sc, scan={"first": True})
    res = result(sc, tid)
    per_doc = {}
    for f in res["findings"]:
        per_doc[f["doc"]] = per_doc.get(f["doc"], 0) + 1
    assert per_doc == {"alpha": 1, "gamma": 1}
    assert v["progress"]["done"] == v["progress"]["total"]


def test_nothing_found_gives_empty_result_without_final_step(sc):
    tid, v = run(sc, question="Какая температура кипения ртути?")
    res = result(sc, tid)
    assert v["state"] == "done" and res["findings"] == [] and res["final_text"] == "" and res["has_result"]
    assert "final" not in [s["key"] for s in []]


def test_final_mode_none_and_per_file(sc):
    tid, v = run(sc, scan={"final_mode": "none"})
    assert result(sc, tid)["final_text"] == "" and result(sc, tid)["findings"]
    tid, v = run(sc, scan={"final_mode": "per_file"})
    r = result(sc, tid)
    assert r["final_text"].startswith("## alpha") and "## gamma" in r["final_text"] and set(r["final"]["per_doc"]) == {"alpha", "gamma"}


def test_parallel_gives_the_same_findings_in_the_same_order(sc):
    tid1, _ = run(sc)
    tid2, v2 = run(sc, scan={"parallel": 4})
    a = [(f["doc"], f["idx"], f["text"]) for f in result(sc, tid1)["findings"]]
    b = [(f["doc"], f["idx"], f["text"]) for f in result(sc, tid2)["findings"]]
    assert a == b and v2["state"] == "done"


def test_token_windows_are_calibrated_from_prompt_eval_count(sc):
    post_json(f"{sc.fake}/__control", {"chars_per_token": 2.0})
    tid, v = run(sc, scan={"window_size": 600, "window_unit": "tokens", "overlap": 50})
    assert v["state"] == "done"
    docs = sc.app_.state.svc.db.query("SELECT win_chars, cpt FROM scan_docs WHERE task_id=?", (tid,))
    assert docs and all(1.9 <= d["cpt"] <= 2.2 for d in docs)
    assert all(1100 <= d["win_chars"] <= 1350 for d in docs)           # 600 токенов × ≈2 символа
    assert sc.app_.state.svc.db.query_one("SELECT value_json FROM task_checkpoints WHERE task_id=? AND key='calib'", (tid,))


def test_truncated_prompts_are_detected_and_can_be_retried_with_smaller_windows(sc):
    post_json(f"{sc.fake}/__control", {"truncate": True, "chars_per_token": 1.5})
    tid, v = run(sc, params={"num_ctx": 2048, "temperature": 0.1, "num_predict": 100}, scan={"window_size": 4000, "overlap": 100, "final_mode": "none"})
    res = result(sc, tid)
    assert res["windows"]["truncated"] and v["counters"]["truncated"] == len(res["windows"]["truncated"])
    assert any(w["code"] == "PROMPT_TRUNCATED" and w["params"]["count"] == len(res["windows"]["truncated"]) for w in v["warnings"])
    n_trunc = len(res["windows"]["truncated"])
    post_json(f"{sc.fake}/__control", {"truncate": False})
    r = sc.post(f"/api/search/{tid}/retry", json={"kind": "truncated", "shrink": 0.5})
    assert r.status_code == 201, r.text
    tid2 = r.json()["task"]["id"]
    v2 = wait_task(sc, tid2)
    res2 = result(sc, tid2)
    assert v2["state"] == "done" and v2["parent_id"] == tid
    assert res2["windows"]["truncated"] == []
    assert v2["progress"]["total"] >= 2 * n_trunc                      # каждое усечённое окно заменено подокнами
    rows = sc.app_.state.svc.db.query("SELECT status, COUNT(*) AS n FROM scan_windows WHERE task_id=? GROUP BY status", (tid2,))
    assert {r["status"]: r["n"] for r in rows}["split"] == n_trunc
    # находки из подокон попали в результат, а исходные усечённые окна не дублируются
    assert len(res2["findings"]) >= 1 and {f["doc"] for f in res2["findings"]} <= {"alpha", "gamma"}


def test_window_errors_are_recorded_and_retry_failed_repairs_them(sc):
    post_json(f"{sc.fake}/__control", {"error_rate": 1.0})
    tid, v = run(sc)
    res = result(sc, tid)
    assert v["state"] == "done" and len(v["errors"]) == res["stat"]["windows"] and res["findings"] == [] and res["final_text"] == ""
    assert res["windows"]["errors"] and v["supports_retry_failed"]
    post_json(f"{sc.fake}/__control", {"error_rate": 0.0})
    r = sc.post(f"/api/tasks/{tid}/retry-failed")
    assert r.status_code in (200, 201), r.text
    v2 = wait_task(sc, r.json()["task"]["id"])
    res2 = result(sc, v2["id"])
    assert v2["state"] == "done" and not v2["errors"] and res2["windows"]["errors"] == []
    assert {f["doc"] for f in res2["findings"]} == {"alpha", "gamma"} and res2["final_text"]


def test_partial_errors_keep_good_windows_and_repair_only_failed_ones(sc):
    post_json(f"{sc.fake}/__control", {"error_rate": 0.4, "seed": 7})
    tid, v = run(sc)
    res = result(sc, tid)
    failed = len(res["windows"]["errors"])
    assert 0 < failed < res["stat"]["windows"]
    post_json(f"{sc.fake}/__control", {"error_rate": 0.0})
    r = sc.post(f"/api/search/{tid}/retry", json={"kind": "errors"})
    v2 = wait_task(sc, r.json()["task"]["id"])
    assert v2["progress"]["total"] == failed                         # пересчитаны только упавшие окна
    full, _ = None, None
    tid3, _ = run(sc)
    a = [(f["doc"], f["idx"], f["text"]) for f in result(sc, v2["id"])["findings"]]
    b = [(f["doc"], f["idx"], f["text"]) for f in result(sc, tid3)["findings"]]
    assert a == b                                                    # результат повтора = результат чистого прогона


def test_retry_final_only(sc):
    tid, v = run(sc)
    r = sc.post(f"/api/search/{tid}/retry", json={"kind": "final"})
    assert r.status_code == 201, r.text
    v2 = wait_task(sc, r.json()["task"]["id"])
    assert v2["state"] == "done" and v2["progress"]["total"] in (0, None) or v2["progress"]["done"] == 0
    assert result(sc, v2["id"])["final_text"] == result(sc, tid)["final_text"]
    assert sc.post(f"/api/search/{tid}/retry", json={"kind": "errors"}).status_code == 409           # ошибок нет


def test_ollama_going_down_interrupts_and_continue_resumes_without_repeating(sc, monkeypatch):
    calls = {"n": 0, "down_at": 6, "down": True}
    orig = OllamaClient.chat

    async def flaky(self, model, messages, **kw):
        calls["n"] += 1
        if calls["down"] and calls["n"] == calls["down_at"]:
            raise OllamaDown("down", "simulated")
        return await orig(self, model, messages, **kw)

    monkeypatch.setattr(OllamaClient, "chat", flaky)
    tid = start(sc)
    v = wait_task(sc, tid)
    assert v["state"] == "interrupted" and v["error"] == "code:ollama_down"
    done_before = v["progress"]["done"]
    assert done_before == calls["n"] - 2 and done_before > 0          # минус пробный запрос калибровки и сбойный вызов
    calls["down"] = False
    total_calls_before = calls["n"]
    r = sc.post(f"/api/tasks/{tid}/continue")
    assert r.status_code == 200, r.text
    v2 = wait_task(sc, tid)
    assert v2["state"] == "done"
    total = v2["progress"]["total"]
    final_calls = 1
    assert calls["n"] - total_calls_before == (total - done_before) + final_calls        # прежние окна повторно не считались
    clean, _ = run(sc)
    assert [(f["doc"], f["idx"]) for f in result(sc, tid)["findings"]] == [(f["doc"], f["idx"]) for f in result(sc, clean)["findings"]]


def test_cancel_keeps_partial_findings(sc):
    post_json(f"{sc.fake}/__control", {"latency_s": 0.05})
    tid = start(sc)
    deadline = time.time() + 20
    while time.time() < deadline and sc.get(f"/api/tasks/{tid}").json()["task"]["progress"]["done"] < 3:
        time.sleep(0.02)
    sc.post(f"/api/tasks/{tid}/cancel")
    v = wait_task(sc, tid)
    assert v["state"] == "canceled" and 3 <= v["progress"]["done"] < v["progress"]["total"]
    assert sc.get(f"/api/search/{tid}/result").status_code == 200


def test_two_stage_final_when_findings_do_not_fit_the_context(sc):
    big = sc.docs_dir / "big.md"
    make_md(big, 40, set(range(1, 41)), lines=3)
    tid, v = run(sc, params={"num_ctx": 1536, "temperature": 0.1, "num_predict": 200},
                 scan={"window_size": 600, "overlap": 50, "final_num_predict": 200, "glob": "big.md"})
    res = result(sc, tid)
    assert v["state"] == "done" and res["final"]["two_stage"] and res["final"]["calls"] > 2
    assert any(w["code"] == "FINAL_TWO_STAGE" for w in v["warnings"])
    assert len(res["findings"]) >= 20 and res["final_text"]                      # полный список находок сохранён без потерь


def test_no_page_markers_warns_and_findings_have_no_pages(sc):
    plain = sc.docs_dir / "plain.md"
    plain.write_text("# plain\n\n" + (HIT.format(p=0) + "\n\n") * 3, encoding="utf-8")
    tid, v = run(sc, scan={"glob": "plain.md"})
    res = result(sc, tid)
    assert any(w["code"] == "NO_PAGE_MARKERS" for w in v["warnings"])
    assert res["findings"] and all(f["where"] == "" and f["page_lo"] is None for f in res["findings"])


def test_changed_file_between_interruption_and_continue_is_rescanned(sc, monkeypatch):
    calls = {"n": 0}
    orig = OllamaClient.chat

    async def flaky(self, model, messages, **kw):
        calls["n"] += 1
        if calls["n"] == 4:
            raise OllamaDown("down", "simulated")
        return await orig(self, model, messages, **kw)

    monkeypatch.setattr(OllamaClient, "chat", flaky)
    tid = start(sc)
    assert wait_task(sc, tid)["state"] == "interrupted"
    make_md(sc.docs_dir / "alpha.md", 12, {5})                          # файл изменили, пока задача стояла
    assert sc.post(f"/api/tasks/{tid}/continue").status_code == 200
    v = wait_task(sc, tid)
    assert v["state"] == "done" and any(w["code"] == "SCAN_FILE_CHANGED" for w in v["warnings"])
    alpha = [f for f in result(sc, tid)["findings"] if f["doc"] == "alpha"]
    assert alpha and all(f["page_lo"] <= 5 <= f["page_hi"] for f in alpha)


def test_settings_remember_last_targets_and_options(sc):
    run(sc, scan={"window_size": 1700, "overlap": 100})
    vals = sc.get("/api/settings").json()["values"]
    assert vals["search.targets"] == [str(sc.docs_dir)] and vals["scan.options"]["window_size"] == 1700


def test_generic_retry_of_a_retry_run_restarts_the_full_scan(sc):
    post_json(f"{sc.fake}/__control", {"error_rate": 1.0})
    tid, _ = run(sc)
    post_json(f"{sc.fake}/__control", {"error_rate": 0.0})
    r = sc.post(f"/api/search/{tid}/retry", json={"kind": "errors"})
    v2 = wait_task(sc, r.json()["task"]["id"])
    assert "retry" in v2["params"]
    r = sc.post(f"/api/tasks/{v2['id']}/retry")
    v3 = wait_task(sc, r.json()["task"]["id"])
    assert "retry" not in v3["params"] and v3["progress"]["total"] == result(sc, tid)["stat"]["windows"]      # весь документ заново


def test_parallel_failure_cancels_the_other_requests_and_continue_works(sc, monkeypatch):
    """Ollama «падает» на одном из параллельных окон: остальные отменяются, фоновых хвостов нет, продолжение дорабатывает."""
    import asyncio

    calls = {"n": 0, "down": True, "active": 0, "max_after_stop": 0}
    orig = OllamaClient.chat

    async def flaky(self, model, messages, **kw):
        calls["n"] += 1
        me = calls["n"]
        if calls["down"] and me == 7:
            raise OllamaDown("down", "simulated")
        calls["active"] += 1
        try:
            await asyncio.sleep(0.05)
            return await orig(self, model, messages, **kw)
        finally:
            calls["active"] -= 1

    monkeypatch.setattr(OllamaClient, "chat", flaky)
    tid = start(sc, scan={"parallel": 3})
    v = wait_task(sc, tid)
    assert v["state"] == "interrupted" and v["error"] == "code:ollama_down"
    time.sleep(0.3)
    assert calls["active"] == 0                                  # ничего не осталось в полёте
    n_done = sc.app_.state.svc.db.query_one("SELECT COUNT(*) AS n FROM scan_windows WHERE task_id=?", (tid,))["n"]
    calls["down"] = False
    sc.post(f"/api/tasks/{tid}/continue")
    v2 = wait_task(sc, tid)
    assert v2["state"] == "done" and v2["progress"]["done"] == v2["progress"]["total"]
    clean, _ = run(sc, scan={"parallel": 3})
    assert [(f["doc"], f["idx"]) for f in result(sc, tid)["findings"]] == [(f["doc"], f["idx"]) for f in result(sc, clean)["findings"]]
    assert n_done >= 1


def test_first_option_survives_interruption_between_finding_and_skip(sc):
    """Прервали сразу после находки, до записи «пропущенных» окон: после продолжения в файле остаётся одна находка."""
    tid, v = run(sc, scan={"first": True, "glob": "alpha.md"})
    db = sc.app_.state.svc.db
    assert len(result(sc, tid)["findings"]) == 1
    skipped = db.query_one("SELECT COUNT(*) AS n FROM scan_windows WHERE task_id=? AND status='skipped'", (tid,))["n"]
    assert skipped > 0
    db.execute("DELETE FROM scan_windows WHERE task_id=? AND status='skipped'", (tid,))          # «авария» до записи пропусков
    db.execute("UPDATE tasks SET state='interrupted', error='code:app_closed' WHERE id=?", (tid,))
    assert sc.post(f"/api/tasks/{tid}/continue").status_code == 200
    v = wait_task(sc, tid)
    assert v["state"] == "done" and len(result(sc, tid)["findings"]) == 1
    assert db.query_one("SELECT COUNT(*) AS n FROM scan_windows WHERE task_id=? AND status='skipped'", (tid,))["n"] == skipped
