"""M2: HTTP API раздела Docling, переделка страниц, привязка исходников, оценка времени."""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import pytest

from conftest import DATA
from test_docling_tasks import FAKE, dc, fake_opts, run, scan_items, wait_task  # noqa: F401  (фикстура dc и помощники)


def test_status_before_and_after_check(dc):
    st = dc.get("/api/docling/status").json()
    assert st["python"] == sys.executable and st["python_source"] == "setting" and st["worker_state"] == "stopped"
    assert st["capabilities"] is None and st["output_dir"].endswith("Готовые md")
    r = dc.post("/api/docling/check")
    assert r.status_code == 200
    d = r.json()
    ids = {i["id"]: i for i in d["items"]}
    assert ids["python"]["status"] == "ok" and ids["page_range"]["status"] == "ok" and ids["ocr:easyocr"]["data"]["langs"] == ["en", "ru", "de"]
    assert d["capabilities"]["page_range"] and "tesseract_cli" in d["capabilities"]["ocr_engines"]
    st = dc.get("/api/docling/status").json()
    assert st["capabilities"]["version"] == "fake-0.0" and st["last_check"]["items"] and st["worker_state"] in ("stopped", "warm")
    again = dc.get("/api/docling/options").json()
    assert again["capabilities"]["page_range"] and again["availability"]["do_formulas"]["available"]


def test_capabilities_persist_across_restart_file(dc):
    dc.post("/api/docling/check")
    caps_file = dc.app.state.svc.docling._caps_file
    assert json.loads(caps_file.read_text(encoding="utf-8"))["page_range"] is True


def test_check_reports_missing_models_and_trial_failure(dc):
    dc.monkeypatch.setenv("FAKE_DOCLING_OPTS", json.dumps({"delay_per_page": 0.01, "artifacts_ok": False}))
    items = {i["id"]: i for i in dc.post("/api/docling/check").json()["items"]}
    assert items["artifacts"]["status"] == "fail" and items["artifacts"]["data"]["missing"] == ["layout"]
    t = dc.post("/api/docling/trial").json()
    assert t["ok"] is False and "LocalEntryNotFoundError" in t["error"] and t["offline"] is True


def test_trial_success(dc):
    t = dc.post("/api/docling/trial").json()
    assert t["ok"] is True and t["method"] == "initialize_pipeline"


def test_check_without_interpreter_is_clear_error(dc):
    dc.put("/api/settings", json={"values": {"docling.python": "/definitely/missing/python"}})
    r = dc.post("/api/docling/check")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "python_missing"
    assert dc.get("/api/docling/status").json()["python"] is None


def test_scan_endpoint_and_summary_with_history_speed(dc):
    r = dc.post("/api/docling/scan", json={"path": str(dc.src)}).json()
    assert len(r["files"]) == 3 and r["summary"]["pages"] == 13 and r["summary"]["eta_seconds"] is None
    assert r["output_dir"].endswith("Готовые md") and "pdf" in r["formats"]
    assert dc.post("/api/docling/scan", json={"path": str(dc.src / "nope")}).status_code == 404
    assert dc.post("/api/docling/scan", json={"path": str(dc.src), "template": "{x}"}).status_code == 422
    run(dc)                                                                   # накопить историю скорости
    shutil.rmtree(dc.out)
    r2 = dc.post("/api/docling/scan", json={"path": str(dc.src)}).json()
    assert r2["summary"]["eta_seconds"] is not None and r2["summary"]["eta_seconds"] > 0   # оценка по скорости предыдущих конвертаций
    unsel = [{**f, "selected": f["name"] == "ru_manual.pdf"} for f in r2["files"]]
    s = dc.post("/api/docling/summary", json={"files": unsel}).json()
    assert s["selected"] == 1 and s["pages"] == 6


def test_warnings_endpoint(dc):
    dc.post("/api/docling/check")
    files = dc.post("/api/docling/scan", json={"path": str(dc.src)}).json()["files"]
    base = dc.post("/api/docling/warnings", json={"files": files}).json()["warnings"]
    assert [w["code"] for w in base] == ["DOCLING_NO_GPU"]                       # заглушка сообщает «CUDA нет»: только инфо
    r = dc.post("/api/docling/warnings", json={"files": files, "options": {"ocr_langs": ["ru", "xx"]}}).json()["warnings"]
    assert {w["code"] for w in r} == {"OCR_LANG_MISSING", "DOCLING_NO_GPU"}
    assert next(w for w in r if w["code"] == "OCR_LANG_MISSING")["params"]["lang"] == "xx"
    assert dc.post("/api/docling/warnings", json={"options": {"images_scale": 99}}).status_code == 422
    dc.put("/api/settings", json={"values": {"docling.python": "/definitely/missing/python"}})
    assert [w["code"] for w in dc.post("/api/docling/warnings", json={}).json()["warnings"]] == ["DOCLING_MISSING"]


def test_convert_validates_input(dc):
    assert dc.post("/api/docling/convert", json={"items": []}).status_code == 422
    assert dc.post("/api/docling/convert", json={"items": [{"path": "x"}], "options": {"ocr_engine": "magic"}}).status_code == 422
    assert dc.put("/api/settings", json={"values": {"docling.options": {"images_scale": 0}}}).status_code == 422
    r = dc.put("/api/settings", json={"values": {"docling.options": {"ocr_langs": ["ru"], "portion_pages": 4}}})
    assert r.json()["values"]["docling.options"]["portion_pages"] == 4


def test_page_ok_updates_traffic_light(dc):
    run(dc)
    d = next(d for d in dc.get("/api/docling/docs").json()["docs"] if d["md_path"].endswith("sub__mixed.md"))
    assert d["quality"]["suspicious"] == [3]
    q = dc.post(f"/api/docling/docs/{d['id']}/page-ok", json={"pages": [3]}).json()["quality"]
    assert q["suspicious"] == [] and q["level"] == "green" and next(p for p in q["pages"] if p["page"] == 3)["ok"]
    assert dc.get(f"/api/docling/docs/{d['id']}").json()["doc"]["quality"]["level"] == "green"        # запомнено в БД
    q = dc.post(f"/api/docling/docs/{d['id']}/page-ok", json={"pages": [3], "ok": False}).json()["quality"]
    assert q["suspicious"] == [3]
    assert dc.get("/api/docling/docs/999").status_code == 404


def test_redo_pages_with_forced_ocr_replaces_only_those_sections(dc):
    dc.monkeypatch.setenv("FAKE_DOCLING_OPTS", json.dumps({"delay_per_page": 0.01, "empty_pages": [2, 3]}))
    run(dc, scan_items(dc, dc.src / "sub" / "mixed.pdf")[0])
    d = next(d for d in dc.get("/api/docling/docs").json()["docs"] if d["md_path"].endswith("mixed.md"))
    before = Path(d["md_path"]).read_text(encoding="utf-8")
    assert "[Стр. 2]" not in before and "[Стр. 3]" not in before and "[Стр. 1]" in before
    assert d["quality"]["empty"] == [2, 3]
    r = dc.post(f"/api/docling/docs/{d['id']}/redo", json={"pages": [2, 3]})
    assert r.status_code == 201
    v = wait_task(dc, r.json()["task"]["id"])
    assert v["state"] == "done" and v["progress"]["done"] == 2 and v["progress"]["unit"] == "pages"
    after = Path(d["md_path"]).read_text(encoding="utf-8")
    from app.docling.quality import split_markdown_pages
    b, a = split_markdown_pages(before), split_markdown_pages(after)
    assert a[1] == b[1]                                                         # страница 1 не тронута
    assert sorted(a) == [1, 2, 3] and "(OCR)" in a[2] and "(OCR)" in a[3] and after.startswith("# mixed")
    q = dc.get(f"/api/docling/docs/{d['id']}").json()["doc"]["quality"]
    assert q["empty"] == [] and q["total_pages"] == 3                           # отчёт обновлён
    steps = dc.get(f"/api/tasks/{v['id']}/steps").json()["steps"]
    assert len(steps) == 1 and steps[0]["weight"] == 2                          # подряд идущие страницы 2–3 — одной порцией


def test_redo_rejects_without_page_range_or_source(dc):
    run(dc, scan_items(dc, dc.src / "en_guide.pdf")[0])
    d = dc.get("/api/docling/docs").json()["docs"][0]
    assert dc.post(f"/api/docling/docs/{d['id']}/redo", json={"pages": []}).status_code == 422
    (dc.src / "en_guide.pdf").unlink()
    assert dc.post(f"/api/docling/docs/{d['id']}/redo", json={"pages": [1]}).json()["detail"]["code"] == "source_missing"
    (dc.src / "en_guide.pdf").write_bytes(b"%PDF")
    dc.monkeypatch.setenv("FAKE_DOCLING_OPTS", json.dumps({"delay_per_page": 0.01, "page_range": False}))
    dc.post("/api/docling/check")                                              # версия сообщила: page_range нет
    r = dc.post(f"/api/docling/docs/{d['id']}/redo", json={"pages": [1]})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "no_page_range"


def test_bind_endpoint_for_script_made_markdown(dc):
    shutil.copytree(DATA / "md", dc.out)
    r = dc.post("/api/docling/bind", json={"src_root": str(dc.src)}).json()
    assert sorted(b["md"] for b in r["bound"]) == ["en_guide.md", "ru_manual.md", "sub__mixed.md"] and r["missing"] == ["no_markers.md"]
    docs = dc.get("/api/docling/docs").json()["docs"]
    assert len(docs) == 3 and all(d["src_exists"] and d["md_exists"] for d in docs)
    items, scan = scan_items(dc)
    assert {f["name"]: f["state"] for f in scan["files"]} == {"ru_manual.pdf": "done", "en_guide.pdf": "done", "mixed.pdf": "done"}
    assert dc.post("/api/docling/bind", json={"src_root": str(dc.src / "zzz")}).status_code == 404
    d = next(d for d in docs if d["md_path"].endswith("ru_manual.md"))
    assert dc.delete(f"/api/docling/docs/{d['id']}").json() == {"ok": True} and len(dc.get("/api/docling/docs").json()["docs"]) == 2
    assert (dc.out / "ru_manual.md").exists()                                  # сам .md не удаляется


def test_demo_mode_wires_fake_worker(tmp_path):
    """В демо-режиме конвертация работает «из коробки»: заглушка воркера подставляется настройками-переопределениями."""
    from fastapi.testclient import TestClient

    from app.config import COOKIE_NAME, AppConfig
    from app.main import create_app
    cfg = AppConfig(data_dir=tmp_path / "demo", demo=True)
    with TestClient(create_app(cfg), base_url="http://127.0.0.1") as c:
        c.cookies.set(COOKIE_NAME, cfg.token)
        st = c.get("/api/docling/status").json()
        assert st["python"] == sys.executable and st["worker_path"].endswith("fake_docling_worker.py") and st["offline"] is False
        chk = c.post("/api/docling/check").json()
        assert chk["capabilities"]["page_range"] is True
        src = tmp_path / "src"
        src.mkdir()
        shutil.copy(DATA / "pdf" / "en_guide.pdf", src / "en_guide.pdf")
        sc = c.post("/api/docling/scan", json={"path": str(src)}).json()
        tid = c.post("/api/docling/convert", json={"items": [{"path": f["path"], "root": sc["root"], "pages": f["pages"]} for f in sc["files"]]}).json()["task"]["id"]
        v = wait_task(c, tid)
        assert v["state"] == "done" and (tmp_path / "demo" / "md" / "en_guide.md").exists()
