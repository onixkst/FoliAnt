"""API раздела «Поиск» — сводка перед запуском, проверки запуска, источники для просмотрщика PDF."""
from __future__ import annotations

import shutil
import sys

from app.docling.docs import DocStore
from conftest import DATA, post_json
from test_scan_engine import QUESTION, body, make_md, result, run, sc, start  # noqa: F401  (фикстура sc и помощники)
from app.scan import windows as W


def plan(c, **kw):
    r = c.post("/api/search/plan", json=body(c, **kw))
    assert r.status_code == 200, r.text
    return r.json()


def test_plan_counts_files_and_windows_like_the_script(sc):
    p = plan(sc)
    exp = sum(len(list(W.windows(f.read_text(encoding="utf-8"), 1500, 200))) for f in sc.docs_dir.rglob("*.md"))
    assert p["files"] == 3 and p["windows"] == exp and not p["blocked"] and p["no_markers"] == [] and p["est_seconds"] is None
    assert plan(sc, scan={"glob": "alpha.md"})["files"] == 1
    assert plan(sc, scan={"recursive": False})["files"] == 2                      # вложенная папка не берётся
    p2 = plan(sc, targets=[str(sc.docs_dir / "alpha.md"), str(sc.docs_dir / "alpha.md")])
    assert p2["files"] == 1                                                      # дубликаты путей схлопываются


def test_plan_reports_blocking_reasons_and_warnings(sc):
    assert plan(sc, question="")["blocked"] and "no_question" in plan(sc, question="")["reasons"]
    assert "no_files" in plan(sc, targets=[str(sc.docs_dir / "нет такой")])["reasons"]
    p = plan(sc, params={"num_ctx": 1024, "temperature": 0.1, "num_predict": 600}, scan={"window_size": 10000})
    assert p["blocked"] and any(w["code"] == "WINDOW_GT_CTX" and w["level"] == "error" for w in p["warnings"])
    (sc.docs_dir / "plain.md").write_text("# без страниц\n\nтекст\n", encoding="utf-8")
    p = plan(sc, scan={"glob": "plain.md"})
    assert p["no_markers"] == ["plain.md"] and any(w["code"] == "NO_PAGE_MARKERS" for w in p["warnings"])
    sc.put("/api/settings", json={"values": {"ollama.url": "http://127.0.0.1:1"}})
    assert any(w["code"] == "OLLAMA_DOWN" for w in plan(sc)["warnings"]) and plan(sc)["blocked"]


def test_plan_estimates_time_from_history(sc):
    run(sc)
    p = plan(sc)
    assert p["rate_source"] == "history" and p["est_seconds"] > 0 and p["sec_per_window"] > 0
    assert plan(sc, scan={"parallel": 2})["rate_source"] is None                  # история была для другой параллельности
    assert plan(sc, scan={"window_size": 1500}, params={"num_ctx": 4096, "temperature": 0.1, "num_predict": 600})["rate_source"] is None


def test_scan_start_validation(sc):
    def post(**kw):
        return sc.post("/api/search/scan", json=body(sc, **kw))
    assert post(question="  ").json()["detail"]["code"] == "no_question"
    assert post(mode="bogus").json()["detail"]["code"] == "bad_mode"
    assert post(mode="rag").status_code == 409 and post(mode="hybrid").status_code == 409        # индекса и эмбеддинг-модели ещё нет
    assert post(targets=[str(sc.docs_dir / "нет")]).json()["detail"]["code"] == "no_files"
    assert post(llm="").json()["detail"]["code"] == "no_model" or post(llm="").status_code == 422
    r = post(scan={"parallel": 99})
    assert r.status_code == 422 and r.json()["detail"]["key"] == "parallel"
    r = post(scan={"window_size": 1000, "overlap": 1000})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "overlap_ge_window"
    r = post(params={"num_ctx": 1024, "temperature": 0.1, "num_predict": 600}, scan={"window_size": 10000})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "blocked" and r.json()["detail"]["warnings"]
    r = post(llm="нет-такой-модели:1b")
    assert r.status_code == 409 and r.json()["detail"]["warnings"][0]["code"] == "MODEL_MISSING"
    assert sc.get("/api/tasks").json()["tasks"] == []                             # ни одной задачи не создано


def test_options_endpoint_exposes_spec_defaults_and_prompts(sc):
    o = sc.get("/api/search/options").json()
    assert o["defaults"]["window_size"] == 10000 and o["prompt_defaults"]["system"].startswith("Ты ищешь информацию")
    assert {"question", "doc", "n", "total", "text", "joined", "lang_instruction"} <= set(o["placeholders"])
    assert o["views"] == ["feed", "table", "linked"] and o["mode"] == "scan"


def test_result_of_unknown_task_is_404(sc):
    assert sc.get("/api/search/nope/result").status_code == 404


def test_custom_prompts_are_used_and_persist_in_task_params(sc):
    tid, v = run(sc, scan={"prompts": {"user": "Вопрос: {question}\n\nФрагмент документа {doc} (часть {n} из {total}):\n{text}\n\nОтветь: НЕТ или цитата."}})
    assert v["state"] == "done" and "Ответь: НЕТ или цитата." in v["params"]["scan"]["prompts"]["user"]
    assert result(sc, tid)["findings"]


# ---------------------------------- источники для просмотрщика --------------------------------------
def register_pdf(c, tmp_path):
    src = tmp_path / "Исходники"
    src.mkdir()
    pdf = src / "ru_manual.pdf"
    shutil.copy(DATA / "pdf" / "ru_manual.pdf", pdf)
    md = c.docs_dir / "ru_manual.md"
    md.write_text((DATA / "md" / "ru_manual.md").read_text(encoding="utf-8"), encoding="utf-8")
    svc = c.app_.state.svc
    doc_id = DocStore(svc.db).upsert(str(md), src_path=str(pdf), sha256=None, src_size=pdf.stat().st_size, src_mtime=0, pages=6,
                                     paginated=True, settings={}, quality={})
    return md, pdf, doc_id


def test_viewer_source_pdf_range_and_md_fallback(sc, tmp_path):
    md, pdf, doc_id = register_pdf(sc, tmp_path)
    info = sc.get("/api/viewer/source", params={"md": str(md)}).json()
    assert info["kind"] == "pdf" and info["doc_id"] == doc_id and info["src_name"] == "ru_manual.pdf" and info["pages"] == 6
    full = sc.get(f"/api/viewer/pdf/{doc_id}")
    assert full.status_code == 200 and full.headers["content-type"] == "application/pdf" and full.content[:5] == b"%PDF-"
    assert full.headers["accept-ranges"] == "bytes" and "inline" in full.headers["content-disposition"]
    part = sc.get(f"/api/viewer/pdf/{doc_id}", headers={"Range": "bytes=0-99"})
    assert part.status_code == 206 and len(part.content) == 100 and part.content == full.content[:100]
    assert part.headers["content-range"].startswith("bytes 0-99/")
    # документ без исходника → запасной просмотр Markdown
    other = sc.docs_dir / "alpha.md"
    st = DocStore(sc.app_.state.svc.db)
    st.upsert(str(other), src_path=None, sha256=None, src_size=None, src_mtime=None, pages=12, paginated=True, settings={}, quality={})
    assert sc.get("/api/viewer/source", params={"md": str(other)}).json()["kind"] == "md"
    assert sc.get("/api/viewer/pdf/9999").status_code == 404
    pg = sc.get("/api/viewer/md", params={"md": str(other), "page": 2}).json()
    assert pg["paginated"] and [p["page"] for p in pg["pages"]] == [2] and "Напряжение питания" in pg["pages"][0]["text"]
    rng = sc.get("/api/viewer/md", params={"md": str(other), "start": 2, "end": 4}).json()
    assert [p["page"] for p in rng["pages"]] == [2, 3, 4]


def test_viewer_md_without_markers_returns_whole_text(sc):
    plain = sc.docs_dir / "plain.md"
    plain.write_text("# без страниц\n\nтекст документа\n", encoding="utf-8")
    run(sc, scan={"glob": "plain.md"})                                            # скан регистрирует документ
    r = sc.get("/api/viewer/md", params={"md": str(plain), "page": 3}).json()
    assert r["paginated"] is False and "текст документа" in r["text"]


def test_viewer_refuses_unknown_files_and_non_pdf_sources(sc, tmp_path):
    secret = tmp_path / "secret.md"
    secret.write_text("секрет", encoding="utf-8")
    assert sc.get("/api/viewer/md", params={"md": str(secret)}).status_code == 404
    assert sc.get("/api/viewer/source", params={"md": str(secret)}).status_code == 404
    assert sc.get("/api/viewer/md", params={"md": "../../etc/passwd"}).status_code == 404
    docx = tmp_path / "doc.docx"
    docx.write_bytes(b"PK\x03\x04")
    md = sc.docs_dir / "alpha.md"
    did = DocStore(sc.app_.state.svc.db).upsert(str(md), src_path=str(docx), sha256=None, src_size=4, src_mtime=0, pages=None,
                                               paginated=False, settings={}, quality={})
    assert sc.get(f"/api/viewer/pdf/{did}").status_code == 404                    # не PDF — не отдаём
    assert sc.get("/api/viewer/source", params={"md": str(md)}).json()["kind"] == "other"
    sc.app_.state.svc.db.execute("UPDATE docs SET src_path=? WHERE id=?", (str(tmp_path / "gone.pdf"), did))
    assert sc.get("/api/viewer/source", params={"md": str(md)}).json()["kind"] == "missing"
    assert sc.get(f"/api/viewer/pdf/{did}").status_code == 404


def test_result_lists_document_sources_for_linked_view(sc, tmp_path):
    md, pdf, doc_id = register_pdf(sc, tmp_path)
    tid, v = run(sc, question="Питание узла напряжением", scan={"glob": "ru_manual.md"})
    res = result(sc, tid)
    d = res["docs"][0]
    assert d["name"] == "ru_manual" and d["source"]["kind"] == "pdf" and d["source"]["doc_id"] == doc_id
    assert res["findings"] and res["findings"][0]["md_path"] == str(md)


def test_viewer_finds_documents_by_normalized_path(sc, tmp_path):
    md, pdf, doc_id = register_pdf(sc, tmp_path)
    odd = str(md.parent) + "//./" + md.name                      # те же файлы, записанные иначе (на Windows — и регистр букв)
    assert sc.get("/api/viewer/source", params={"md": odd}).json()["kind"] == "pdf"
    assert sc.get("/api/viewer/md", params={"md": odd, "page": 1}).status_code == 200


def test_question_starting_with_at_sign_does_not_become_an_i18n_key(sc):
    tid, v = run(sc, question="@напряжение питания")
    assert not v["title"].startswith("@") and "напряжение" in v["title"]


# ---------------------------------- память ---------------------------------------------------------
def test_memory_report_lists_processes_and_loaded_models(sc):
    from conftest import post_json
    post_json(f"{sc.fake}/api/chat", {"model": "qwen3:8b", "messages": [], "keep_alive": "5m"})
    m = sc.get("/api/system/memory").json()
    assert m["processes"][0]["label"] == "app" and m["processes"][0]["rss_mb"] > 20 and m["total_mb"] >= m["processes"][0]["rss_mb"]
    assert m["docling_worker"] == "stopped" and [o["name"] for o in m["ollama_models"]] == ["qwen3:8b"]


def test_release_unloads_ollama_models_and_validates_target(sc):
    from conftest import post_json
    post_json(f"{sc.fake}/api/chat", {"model": "qwen3:8b", "messages": [], "keep_alive": "5m"})
    assert sc.post("/api/system/release", json={"target": "bogus"}).status_code == 422
    r = sc.post("/api/system/release", json={"target": "ollama"}).json()
    assert r["ollama"] == ["qwen3:8b"] and sc.get("/api/system/memory").json()["ollama_models"] == []


def test_scan_unloads_the_model_afterwards_unless_disabled(sc):
    from conftest import post_json
    run(sc)
    assert sc.get("/api/system/memory").json()["ollama_models"] == []                      # по умолчанию выгружено
    run(sc, scan={"unload_after": False})
    assert [o["name"] for o in sc.get("/api/system/memory").json()["ollama_models"]] == ["qwen3:8b"]


def test_scan_start_closes_an_idle_docling_worker(sc):
    import asyncio
    svc = sc.app_.state.svc

    class W:
        alive = True
        proc = None

        async def shutdown(self):
            W.closed = True
    W.closed = False
    svc.docling.pool.worker = W()
    run(sc)
    assert W.closed and svc.docling.pool.worker is None


def test_open_source_in_system_program_only_for_registered_documents(sc, tmp_path, monkeypatch):
    md, pdf, doc_id = register_pdf(sc, tmp_path)
    opened = []
    monkeypatch.setattr("app.api.search_api.platform_win.open_in_system", lambda p: opened.append(p) or True)
    r = sc.post(f"/api/viewer/open/{doc_id}")
    assert r.status_code == 200 and [str(o) for o in opened] == [str(pdf)]
    assert sc.post("/api/viewer/open/9999").status_code == 404
    monkeypatch.setattr("app.api.search_api.platform_win.open_in_system", lambda p: False)
    assert sc.post(f"/api/viewer/open/{doc_id}").status_code == 500


def test_user_can_mark_a_flagged_quote_as_correct_and_stats_are_collected_per_model(sc):
    from app.scan.store import ScanStore
    db = sc.app_.state.svc.db
    db.execute("INSERT INTO findings(task_id, doc_idx, idx, doc, md_path, text, q_bad, model) VALUES('t1',0,0,'a.md','/a.md','x',1,'m1')")
    db.execute("INSERT INTO findings(task_id, doc_idx, idx, doc, md_path, text, q_bad, model) VALUES('t1',0,1,'a.md','/a.md','y',2,'m1')")
    ids = [r["id"] for r in db.query("SELECT id FROM findings ORDER BY id")]
    r = sc.post(f"/api/search/findings/{ids[0]}/quote-ok", json={"ok": True})
    assert r.status_code == 200 and r.json()["finding"]["user_ok"] is True
    assert sc.get("/api/search/quote-stats").json()["models"] == [{"model": "m1", "flagged": 2, "false_flags": 1, "false_pct": 50}]
    assert "user_ok" not in sc.post(f"/api/search/findings/{ids[0]}/quote-ok", json={"ok": False}).json()["finding"]
    assert sc.get("/api/search/quote-stats").json()["models"][0]["false_flags"] == 0
    assert sc.post("/api/search/findings/99999/quote-ok", json={}).status_code == 404
    assert ScanStore(db).findings("t1")[1].get("user_ok") is None
