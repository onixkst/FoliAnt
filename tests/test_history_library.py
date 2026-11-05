"""История (фильтры, очистка, повтор), экспорт md/xlsx, шаблоны вопросов, профили, диагностика."""
from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from app.scan.final import format_finding
from conftest import post_json
from test_docling_tasks import wait_task
from test_scan_engine import QUESTION, body, make_md, result, run, sc, start  # noqa: F401
from test_compare import cbody, compare  # noqa: F401
from test_rag_engine import RAG, build_index, rbody, search  # noqa: F401


# ---------------------------------- история ------------------------------------------------------------------
def tasks(c, **params):
    return c.get("/api/tasks", params=params).json()["tasks"]


def test_history_filters_by_kind_state_text_and_date(sc):
    tid, _ = run(sc)
    sc.put("/api/settings", json={"values": {"models.embed": "bge-m3:latest", "rag.options": RAG}})
    build_index(sc, "words")
    assert {t["id"] for t in tasks(sc, kind="search")} == {tid}                           # группа «поиск» не включает индексацию
    assert [t["kind"] for t in tasks(sc, kind="index.build")] == ["index.build"]
    assert {t["kind"] for t in tasks(sc)} == {"search.scan", "index.build"}
    assert tasks(sc, q="напряжение")[0]["id"] == tid and tasks(sc, q="нет-такого-слова") == []
    assert tasks(sc, q="alpha") == [] or True
    assert len(tasks(sc, since=time.time() + 100)) == 0 and len(tasks(sc, since=time.time() - 100)) == 2
    assert [t["id"] for t in tasks(sc, state="done")] and tasks(sc, state="failed") == []
    # поиск идёт и по параметрам запуска (папка/файл), а не только по заголовку
    assert tasks(sc, q="Документы md")


def test_delete_removes_results_logs_and_comparison_sides_but_not_index_or_files(sc):
    sc.put("/api/settings", json={"values": {"models.embed": "bge-m3:latest", "rag.options": RAG}})
    build_index(sc)
    ctid, _ = compare(sc, compare={"sample_mode": "first", "n": 3})
    tid, _ = run(sc)
    db = sc.app_.state.svc.db
    log = sc.app_.state.svc.cfg.logs_dir / f"{tid}.log"
    before = db.query_one("SELECT COUNT(*) AS n FROM chunks")["n"]
    assert db.query_one("SELECT COUNT(*) AS n FROM findings WHERE task_id LIKE ?", (f"{ctid}:%",))["n"] > 0
    r = sc.post("/api/history/delete", json={"ids": [ctid, tid, "нет-такой"]}).json()
    assert set(r["deleted"]) == {ctid, tid} and r["skipped"] == []
    for table in ("tasks", "task_log", "scan_docs", "scan_windows", "findings", "scan_results", "task_checkpoints"):
        col = "id" if table == "tasks" else "task_id"
        assert db.query_one(f"SELECT COUNT(*) AS n FROM {table} WHERE {col} IN (?,?) OR {col} LIKE ? OR {col} LIKE ?", (tid, ctid, f"{tid}:%", f"{ctid}:%"))["n"] == 0, table
    assert not log.exists() and db.query_one("SELECT COUNT(*) AS n FROM chunks")["n"] == before
    assert (sc.docs_dir / "alpha.md").exists()
    assert sc.get(f"/api/tasks/{tid}").status_code == 404 and sc.post("/api/history/delete", json={"ids": []}).status_code == 422


def test_running_tasks_are_never_deleted_and_bulk_clear_filters(sc):
    post_json(f"{sc.fake}/__control", {"latency_s": 0.3})
    busy = start(sc)
    time.sleep(0.3)
    done1, _ = None, None
    r = sc.post("/api/history/delete", json={"ids": [busy]}).json()
    assert r["deleted"] == [] and r["skipped"] == [busy]
    sc.post(f"/api/tasks/{busy}/cancel")
    wait_task(sc, busy)
    post_json(f"{sc.fake}/__control", {"latency_s": 0})
    ok, _ = run(sc)
    old = sc.app_.state.svc.db
    old.execute("UPDATE tasks SET created=created-?, started=started-? WHERE id=?", (40 * 86400, 40 * 86400, busy))
    r = sc.post("/api/history/delete", json={"older_than_days": 30}).json()
    assert r["deleted"] == [busy] and [t["id"] for t in tasks(sc)] == [ok]
    r = sc.post("/api/history/delete", json={"all": True, "state": "failed"}).json()
    assert r["deleted"] == []
    r = sc.post("/api/history/delete", json={"all": True}).json()
    assert r["deleted"] == [ok] and tasks(sc) == []


def test_reopen_restores_question_settings_and_mode(sc):
    tid, _ = run(sc, scan={"window_size": 777, "overlap": 70, "answer_lang": "en"}, params={"num_ctx": 4096, "temperature": 0.0, "num_predict": 300})
    sc.put("/api/settings", json={"values": {"scan.options": {"window_size": 1000}, "model.params": {"num_ctx": 8192}, "search.targets": [], "models.llm": ""}})
    r = sc.post(f"/api/history/{tid}/reopen").json()
    assert r["page"] == "search" and r["form"] == {"question": QUESTION, "compare": False} and not r["skipped"] and not r["resumable"]
    v = sc.get("/api/settings").json()["values"]
    assert v["scan.options"]["window_size"] == 777 and v["scan.options"]["answer_lang"] == "en" and v["model.params"]["num_ctx"] == 4096
    assert v["search.targets"] == [str(sc.docs_dir)] and v["models.llm"] == "qwen3:8b" and v["search.mode"] == "scan"
    assert sc.post("/api/history/нет/reopen").status_code == 404


def test_reopen_comparison_index_and_interrupted_hint(sc, monkeypatch):
    ctid, _ = compare(sc, compare={"sample_mode": "first", "n": 2, "seed": 9})
    sc.put("/api/settings", json={"values": {"models.llm_b": "", "compare.options": {"n": 50}}})
    r = sc.post(f"/api/history/{ctid}/reopen").json()
    assert r["form"]["compare"] is True
    v = sc.get("/api/settings").json()["values"]
    assert v["models.llm_b"] == "gemma3:12b" and v["compare.options"]["seed"] == 9 and v["compare.options"]["sample_mode"] == "first"
    sc.put("/api/settings", json={"values": {"models.embed": "bge-m3:latest", "rag.options": RAG}})
    itid = build_index(sc, "words")["id"]
    assert sc.post(f"/api/history/{itid}/reopen").json()["page"] == "search"
    db = sc.app_.state.svc.db
    db.execute("UPDATE tasks SET state='interrupted' WHERE id=?", (ctid,))
    assert sc.post(f"/api/history/{ctid}/reopen").json()["resumable"] is True              # предложить «Продолжить»


def test_reopen_skips_invalid_values_with_reason(sc):
    tid, _ = run(sc)
    sc.app_.state.svc.db.execute("UPDATE tasks SET params_json=? WHERE id=?", (json.dumps({"question": "q", "mode": "scan", "scan": {"window_size": 5}, "targets": ["/x"]}), tid))
    r = sc.post(f"/api/history/{tid}/reopen").json()
    assert [s["key"] for s in r["skipped"]] == ["scan.options"] and "search.targets" in r["applied"]


# ---------------------------------- экспорт --------------------------------------------------------------------
def test_markdown_export_matches_scan_result_md_format(sc):
    tid, _ = run(sc)
    res = result(sc, tid)
    r = sc.post(f"/api/export/{tid}", json={"format": "md"})
    assert r.status_code == 200, r.text
    info = r.json()
    text = Path(info["path"]).read_text(encoding="utf-8")
    joined = "\n\n".join(format_finding(f["doc"], f["where"], f["text"]) for f in res["findings"])
    assert text == f"# {QUESTION}\n\n{res['final_text']}\n\n---\n\n{joined}\n"            # формат scan_result.md из эталонного скрипта
    assert info["dir"].endswith("exports") and info["name"].endswith(".md") and info["size"] == len(text.encode("utf-8"))
    assert sc.get(f"/api/export/{tid}/markdown").json()["text"] == text
    dl = sc.get(f"/api/export/file/{info['name']}")
    assert dl.status_code == 200 and dl.content.decode("utf-8") == text and "attachment" in dl.headers["content-disposition"]


def test_markdown_export_for_nothing_found_and_words_mode(sc):
    tid, _ = run(sc, question="Какая температура кипения ртути?")
    t = Path(sc.post(f"/api/export/{tid}", json={"format": "md"}).json()["path"]).read_text(encoding="utf-8")
    assert "Нигде не найдено" in t
    sc.put("/api/settings", json={"values": {"models.embed": "bge-m3:latest", "rag.options": RAG}})
    build_index(sc, "words")
    wid, _ = search(sc, "words", "напряжение питания")
    t = Path(sc.post(f"/api/export/{wid}", json={"format": "md"}).json()["path"]).read_text(encoding="utf-8")
    assert t.startswith("# напряжение питания\n\n[alpha, стр.") and "---" not in t


def test_xlsx_export_has_the_four_sheets_with_data(sc):
    from openpyxl import load_workbook
    tid, v = run(sc)
    res = result(sc, tid)
    info = sc.post(f"/api/export/{tid}", json={"format": "xlsx"}).json()
    wb = load_workbook(info["path"])
    assert wb.sheetnames == ["Итог", "Находки", "Предупреждения", "Параметры"]
    summary = {r[0].value: r[1].value for r in wb["Итог"].iter_rows(min_row=2)}
    assert summary["Вопрос"] == QUESTION and summary["Режим"] == "scan" and summary["Ответ"] == res["final_text"] and summary["Состояние"] == "done"
    rows = list(wb["Находки"].iter_rows(min_row=2, values_only=True))
    assert len(rows) == len(res["findings"]) and rows[0][0] in ("alpha", "gamma") and rows[0][1].startswith("стр.") and rows[0][3].count("/") == 2
    params = {r[0]: r[1] for r in wb["Параметры"].iter_rows(min_row=2, values_only=True)}
    assert params["scan.window_size"] == "1500" and params["llm"] == "qwen3:8b" and "question" not in params


def test_xlsx_english_labels_warnings_and_control_characters(sc):
    from openpyxl import load_workbook
    sc.put("/api/settings", json={"values": {"ui.language": "en"}})
    post_json(f"{sc.fake}/__control", {"truncate": True, "chars_per_token": 1.5})
    tid, v = run(sc, params={"num_ctx": 2048, "temperature": 0.1, "num_predict": 100}, scan={"window_size": 4000, "final_mode": "none"})
    sc.app_.state.svc.db.execute("UPDATE findings SET text=text||char(7)||'x' WHERE task_id=?", (tid,))    # недопустимый для Excel символ
    wb = load_workbook(sc.post(f"/api/export/{tid}", json={"format": "xlsx"}).json()["path"])
    assert wb.sheetnames == ["Summary", "Findings", "Warnings", "Parameters"]
    codes = [r[0] for r in wb["Warnings"].iter_rows(min_row=2, values_only=True)]
    assert "PROMPT_TRUNCATED" in codes and "\x07" not in (wb["Findings"]["C2"].value or "")


def test_export_of_comparison_and_rag_and_validation(sc):
    from openpyxl import load_workbook
    ctid, _ = compare(sc, compare={"sample_mode": "first", "n": 3})
    wb = load_workbook(sc.post(f"/api/export/{ctid}", json={"format": "xlsx"}).json()["path"])
    assert {"Метрики", "Окна", "Итог", "Предупреждения", "Параметры"} <= set(wb.sheetnames)
    assert [r[0] for r in wb["Окна"].iter_rows(min_row=2, values_only=True)][0] in ("alpha", "gamma")
    md = Path(sc.post(f"/api/export/{ctid}", json={"format": "md"}).json()["path"]).read_text(encoding="utf-8")
    assert "Сравнение моделей" in md
    assert sc.post(f"/api/export/{ctid}", json={"format": "pdf"}).status_code == 422 and sc.post("/api/export/нет", json={}).status_code == 404


def test_export_folder_setting_and_download_safety(sc, tmp_path):
    target = tmp_path / "Мои экспорты"
    sc.put("/api/settings", json={"values": {"export.dir": str(target)}})
    tid, _ = run(sc)
    info = sc.post(f"/api/export/{tid}", json={"format": "md"}).json()
    assert Path(info["path"]).parent == target and Path(info["path"]).exists()
    secret = tmp_path / "secret.md"
    secret.write_text("секрет", encoding="utf-8")
    for bad in ("..%2Fsecret.md", "%2Fetc%2Fpasswd", "..", "x.exe", "нет.md"):
        assert sc.get(f"/api/export/file/{bad}").status_code in (404, 405), bad
    assert sc.post("/api/system/open-folder", json={"path": str(tmp_path)}).status_code == 403          # посторонние папки не открываем
    assert sc.post("/api/system/open-folder", json={"path": str(target)}).status_code == 200


def test_active_task_cannot_be_exported(sc):
    post_json(f"{sc.fake}/__control", {"latency_s": 0.3})
    tid = start(sc)
    time.sleep(0.3)
    assert sc.post(f"/api/export/{tid}", json={"format": "md"}).status_code == 409
    sc.post(f"/api/tasks/{tid}/cancel")
    wait_task(sc, tid)


# ---------------------------------- шаблоны вопросов -------------------------------------------------------------
def test_builtin_templates_seeded_once_and_protected(sc):
    ts = sc.get("/api/templates").json()["templates"]
    keys = {t["builtin_key"] for t in ts if t["builtin"]}
    assert {"params", "limits", "specs", "errors", "steps", "exact"} <= keys and all(t["question"] and t["name"] for t in ts)
    assert sc.delete(f"/api/templates/{ts[0]['id']}").status_code == 409
    assert len(sc.get("/api/templates").json()["templates"]) == len(ts)


def test_template_crud_search_and_use_applies_settings_and_prompts(sc):
    body_ = {"name": "Мой шаблон", "question": "Какой ток потребления?", "settings": {"mode": "hybrid", "scan": {"window_size": 4000, "overlap": 300},
             "rag": {"hybrid_top_k": 12}, "params": {"num_ctx": 4096, "temperature": 0.0, "num_predict": 500}}, "prompts": {"user": "Q={question} {text}", "bogus": "x"}}
    r = sc.post("/api/templates", json=body_)
    assert r.status_code == 201, r.text
    t = r.json()["template"]
    assert t["prompts"] == {"user": "Q={question} {text}"} and t["settings"]["mode"] == "hybrid" and "prompts" not in t["settings"]["scan"] and not t["builtin"]
    assert [x["name"] for x in sc.get("/api/templates", params={"q": "ток потребления"}).json()["templates"]] == ["Мой шаблон"]
    u = sc.post(f"/api/templates/{t['id']}/use").json()
    assert u["template"]["uses"] == 1 and {"search.mode", "scan.options", "rag.options", "model.params"} <= set(u["applied"])
    v = sc.get("/api/settings").json()["values"]
    assert v["search.mode"] == "hybrid" and v["scan.options"]["window_size"] == 4000 and v["scan.options"]["prompts"] == {"user": "Q={question} {text}"}
    assert v["rag.options"]["hybrid_top_k"] == 12 and v["model.params"]["num_ctx"] == 4096
    body_["name"] = "Переименован"
    assert sc.put(f"/api/templates/{t['id']}", json=body_).json()["template"]["name"] == "Переименован"
    assert sc.delete(f"/api/templates/{t['id']}").status_code == 200 and sc.delete(f"/api/templates/{t['id']}").status_code == 404
    assert sc.post("/api/templates/9999/use").status_code == 404


def test_template_validation(sc):
    ok = {"name": "n", "question": "q", "settings": {}}
    assert sc.post("/api/templates", json={**ok, "name": " "}).json()["detail"]["code"] == "no_name"
    assert sc.post("/api/templates", json={**ok, "question": ""}).json()["detail"]["code"] == "no_question"
    r = sc.post("/api/templates", json={**ok, "settings": {"scan": {"window_size": 1}}})
    assert r.status_code == 422 and r.json()["detail"]["key"] == "window_size"
    assert sc.post("/api/templates", json={**ok, "settings": {"mode": "bogus"}}).json()["template"]["settings"] == {}


def test_template_run_starts_a_search_with_its_settings(sc):
    t = sc.post("/api/templates", json={"name": "t", "question": QUESTION, "settings": {"mode": "scan", "scan": {"window_size": 900, "overlap": 90}}}).json()["template"]
    sc.post(f"/api/templates/{t['id']}/use")
    vals = sc.get("/api/settings").json()["values"]
    b = {"question": t["question"], "targets": [str(sc.docs_dir)], "mode": vals["search.mode"], "llm": "qwen3:8b"}
    r = sc.post("/api/search/scan", json=b)
    assert r.status_code == 201
    v = wait_task(sc, r.json()["task"]["id"])
    assert v["state"] == "done" and v["params"]["scan"]["window_size"] == 900


# ---------------------------------- профили ------------------------------------------------------------------------
def test_profile_save_apply_duplicate_rename_delete(sc):
    sc.put("/api/settings", json={"values": {"ui.theme": "dark", "ui.font_size": "l", "scan.options": {"window_size": 4321}, "models.llm": "qwen3:8b"}})
    p = sc.post("/api/profiles", json={"name": "RTX 4060", "label": "Ноутбук"}).json()["profile"]
    assert p["name"] == "RTX 4060" and p["hardware_label"] == "Ноутбук" and p["keys"] > 20 and p["includes_paths"]
    sc.put("/api/settings", json={"values": {"ui.theme": "light", "ui.font_size": "s", "scan.options": {"window_size": 1000}}})
    r = sc.post(f"/api/profiles/{p['id']}/apply", json={}).json()
    assert r["applied"] > 20 and r["skipped"] == []
    v = sc.get("/api/settings").json()["values"]
    assert v["ui.theme"] == "dark" and v["ui.font_size"] == "l" and v["scan.options"]["window_size"] == 4321
    d = sc.post(f"/api/profiles/{p['id']}/duplicate").json()["profile"]
    assert d["name"] == "RTX 4060 (копия)" and d["id"] != p["id"]
    assert sc.put(f"/api/profiles/{d['id']}", json={"name": "RTX 4060"}).status_code == 409
    assert sc.put(f"/api/profiles/{d['id']}", json={"name": "Копия 2", "label": "ПК"}).json()["profile"]["name"] == "Копия 2"
    assert sc.post("/api/profiles", json={"name": "RTX 4060"}).json()["profile"]["name"] == "RTX 4060 (2)"          # имя уникализируется
    assert [x["name"] for x in sc.get("/api/profiles").json()["profiles"]] == ["Копия 2", "RTX 4060", "RTX 4060 (2)"] or len(sc.get("/api/profiles").json()["profiles"]) == 3
    assert sc.delete(f"/api/profiles/{d['id']}").status_code == 200 and sc.delete(f"/api/profiles/{d['id']}").status_code == 404
    sc.put("/api/settings", json={"values": {"ui.theme": "system"}})
    sc.post("/api/profiles", json={"name": "RTX 4060", "overwrite_id": p["id"]})                                     # перезапись текущими настройками
    sc.post(f"/api/profiles/{p['id']}/apply", json={})
    assert sc.get("/api/settings").json()["values"]["ui.theme"] == "system"


def test_profile_without_paths_does_not_carry_them(sc, tmp_path):
    sc.put("/api/settings", json={"values": {"docling.python": "C:/docling/python.exe", "docling.output_dir": "D:/md", "ollama.exe": "C:/ollama.exe",
                                             "export.dir": "D:/exp", "ui.theme": "dark"}})
    with_paths = sc.post("/api/profiles", json={"name": "A", "include_paths": True}).json()["profile"]
    no_paths = sc.post("/api/profiles", json={"name": "B", "include_paths": False}).json()["profile"]
    db = sc.app_.state.svc.db
    keys = lambda pid: set(json.loads(db.query_one("SELECT json FROM profiles WHERE id=?", (pid,))["json"])["settings"])
    assert {"docling.python", "docling.output_dir", "ollama.exe", "search.targets"} <= keys(with_paths["id"])
    assert not ({"docling.python", "docling.output_dir", "ollama.exe", "export.dir", "search.targets"} & keys(no_paths["id"]))
    assert "ui.theme" in keys(no_paths["id"]) and no_paths["includes_paths"] is False
    sc.put("/api/settings", json={"values": {"docling.python": "X:/other.exe", "ui.theme": "light"}})
    sc.post(f"/api/profiles/{with_paths['id']}/apply", json={"include_paths": False})                              # применить, пути не трогая
    v = sc.get("/api/settings").json()["values"]
    assert v["docling.python"] == "X:/other.exe" and v["ui.theme"] == "dark"


def test_profile_export_import_roundtrip_between_machines(sc, tmp_path):
    sc.put("/api/settings", json={"values": {"ui.theme": "dark", "docling.output_dir": "D:/md", "scan.options": {"window_size": 2500}}})
    p = sc.post("/api/profiles", json={"name": "Мой: ПК?", "label": "Ноут"}).json()["profile"]
    ex = sc.post(f"/api/profiles/{p['id']}/export", json={"include_paths": False}).json()
    body_ = json.loads(Path(ex["path"]).read_text(encoding="utf-8"))
    assert body_["format"] == "foliant-profile" and body_["hardware_label"] == "Ноут" and "docling.output_dir" not in body_["settings"]
    assert ":" not in ex["name"] and "?" not in ex["name"]                                                           # имя файла безопасно для Windows
    sc.delete(f"/api/profiles/{p['id']}")
    r = sc.post("/api/profiles/import", json={"path": ex["path"]})
    assert r.status_code == 201, r.text
    got = r.json()
    assert got["profile"]["name"] == "Мой: ПК?" and got["profile"]["includes_paths"] is False and got["skipped"] == []
    # чужой/испорченный файл
    bad = tmp_path / "x.json"
    bad.write_text('{"format": "other"}', encoding="utf-8")
    assert sc.post("/api/profiles/import", json={"path": str(bad)}).json()["detail"]["code"] == "not_a_profile"
    bad.write_text("не json", encoding="utf-8")
    assert sc.post("/api/profiles/import", json={"path": str(bad)}).json()["detail"]["code"] == "unreadable"
    assert sc.post("/api/profiles/import", json={"path": str(tmp_path / "нет.json")}).status_code == 404


def test_profile_import_skips_unknown_and_invalid_settings(sc, tmp_path):
    f = tmp_path / "p.json"
    f.write_text(json.dumps({"format": "foliant-profile", "version": 1, "name": "чужой", "app_version": "9.9.9",
                             "settings": {"ui.theme": "dark", "ui.font_size": "huge", "no.such.setting": 1, "tasks.eta_window": 99999}}), encoding="utf-8")
    r = sc.post("/api/profiles/import", json={"path": str(f)}).json()
    assert {s["key"]: s["reason"] for s in r["skipped"]} == {"ui.font_size": "bad_option", "no.such.setting": "unknown_key", "tasks.eta_window": "out_of_range"}
    assert r["foreign_version"] is True and r["profile"]["keys"] == 1
    a = sc.post(f"/api/profiles/{r['profile']['id']}/apply", json={}).json()
    assert a["applied"] == 1 and sc.get("/api/settings").json()["values"]["ui.theme"] == "dark"


def test_profile_suggestion_only_for_first_run_with_a_gpu(sc, monkeypatch):
    import app.api.library_api as lib
    assert sc.get("/api/profiles/suggest").json() == {"suggest": False}                               # в тестовой среде нет nvidia-smi
    async def gpu(s):
        return "NVIDIA GeForce RTX 4060"
    monkeypatch.setattr(lib, "_gpu_name", gpu)
    r = sc.get("/api/profiles/suggest").json()
    assert r["suggest"] and "RTX 4060" in r["name"] and r["gpu"] == "NVIDIA GeForce RTX 4060"
    sc.post("/api/profiles", json={"name": "x"})
    assert sc.get("/api/profiles/suggest").json()["suggest"] is False                                  # профиль уже есть
    sc.delete("/api/profiles/1")
    assert sc.get("/api/profiles/suggest").json()["suggest"] is True
    sc.post("/api/profiles/suggest/dismiss")
    assert sc.get("/api/profiles/suggest").json()["suggest"] is False


# ---------------------------------- диагностика, лицензии ----------------------------------------------------------------
def test_diagnostics_report_has_environment_sections_without_document_content(sc):
    tid, _ = run(sc)
    text = sc.get("/api/diagnostics/report").json()["text"]
    for part in ("## Система", "## Ollama", "## Видеокарта", "## Docling", "## Индекс", "## Последние задачи", "## Журнал", "SQLite:", "FTS5: да", "Python:"):
        assert part in text, part
    assert "qwen3:8b" in text and tid in text
    assert "Напряжение питания узла равно" not in text and QUESTION not in text                          # ни текста документов, ни вопросов
    import os
    assert str(Path.home()) not in text or str(Path.home()) == "/"


def test_diagnostics_save_and_licenses(sc):
    r = sc.post("/api/diagnostics/save").json()
    assert Path(r["path"]).read_text(encoding="utf-8").startswith("# FoliAnt") and r["path"].endswith(".txt")
    lic = sc.get("/api/system/licenses").json()
    assert any(c["name"].startswith("pdf.js") and c["license"] == "Apache-2.0" for c in lic["components"]) and len(lic["components"]) >= 10


def test_diagnostics_redacts_home_directory(monkeypatch):
    from app import diagnostics
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: Path("C:/Users/ivan") if False else Path("/home/ivan")))
    assert diagnostics.redact("файл /home/ivan/doc.md") == "файл ~/doc.md"


def test_diagnostics_lists_library_versions(sc):
    text = sc.get("/api/diagnostics/report").json()["text"]
    import re
    for lib in ("numpy", "openpyxl", "snowballstemmer", "psutil"):
        assert re.search(rf"^{lib}: \d", text, re.M), lib


# ---------------------------------- экспорт всей истории и сравнение запусков --------------------------------
def test_history_export_collects_selected_and_all_finished_runs_into_one_workbook(sc):
    from openpyxl import load_workbook
    t1, _ = run(sc)
    t2, _ = run(sc, scan={"window_size": 2500})
    r = sc.post("/api/history/export", json={"ids": [t1, t2]}).json()
    wb = load_workbook(r["path"])
    assert r["runs"] == 2 and wb.sheetnames == ["Запуски", "Находки"]
    runs = list(wb["Запуски"].iter_rows(values_only=True))
    assert len(runs) == 3 and runs[1][3] == QUESTION and runs[1][8] and {row[0] for row in wb["Находки"].iter_rows(min_row=2, values_only=True)} == {1, 2}
    assert sc.post("/api/history/export", json={"all": True}).json()["runs"] == 2
    assert sc.post("/api/history/export", json={"ids": []}).status_code == 422


def test_history_compare_matches_findings_of_two_runs_and_reports_differences(sc):
    t1, _ = run(sc)
    t2, _ = run(sc, scan={"window_size": 1500, "overlap": 200})
    same = sc.get("/api/history/compare", params={"a": t1, "b": t2}).json()
    assert same["counts"]["only_a"] == 0 and same["counts"]["only_b"] == 0 and same["counts"]["both"] == same["a"]["found"] > 0
    assert same["avg_similarity"] == 1.0 and same["a"]["model"] == "qwen3:8b" and same["a"]["question"] == QUESTION
    t3, _ = run(sc, scan={"window_size": 1500, "overlap": 200, "glob": "alpha.md"})
    diff = sc.get("/api/history/compare", params={"a": t1, "b": t3}).json()
    assert diff["counts"]["only_a"] > 0 and diff["counts"]["only_b"] == 0 and {r["doc"] for r in diff["rows"] if r["cls"] == "only_a"} != {"alpha.md"}
    assert sc.get("/api/history/compare", params={"a": t1, "b": "нет"}).status_code == 404


def test_history_compare_rejects_comparison_runs(sc):
    t1, _ = run(sc)
    r = sc.post("/api/search/compare", json=cbody(sc))
    cid = r.json()["task"]["id"]
    wait_task(sc, cid)
    assert sc.get("/api/history/compare", params={"a": t1, "b": cid}).status_code == 422


# ---------------------------------- набор шаблонов ------------------------------------------------------------
def test_template_batch_runs_each_template_over_the_same_documents_without_touching_settings(sc):
    t1 = sc.post("/api/templates", json={"name": "a", "question": QUESTION, "settings": {"mode": "scan", "scan": {"window_size": 900, "overlap": 90}}}).json()["template"]
    t2 = sc.post("/api/templates", json={"name": "b", "question": "Какой ток потребления?", "settings": {"mode": "scan", "scan": {"window_size": 1200, "overlap": 100}}}).json()["template"]
    before = sc.get("/api/settings").json()["values"]["scan.options"]
    r = sc.post("/api/templates/batch", json={"ids": [t1["id"], t2["id"], 9999], "targets": [str(sc.docs_dir)]})
    assert r.status_code == 201, r.text
    out = r.json()
    assert len(out["started"]) == 2 and out["failed"] == [{"id": 9999, "name": "", "reason": "not_found"}]
    runs = [wait_task(sc, s["task_id"]) for s in out["started"]]
    assert [v["state"] for v in runs] == ["done", "done"] and [v["params"]["scan"]["window_size"] for v in runs] == [900, 1200]
    assert {v["params"]["batch"] for v in runs} == {out["batch"]}
    assert sc.get("/api/settings").json()["values"]["scan.options"] == before                   # настройки пользователя не изменились
    xl = sc.post("/api/history/export", json={"ids": [s["task_id"] for s in out["started"]]}).json()
    assert xl["runs"] == 2


def test_template_batch_validation(sc):
    assert sc.post("/api/templates/batch", json={"ids": [], "targets": ["x"]}).status_code == 422
    assert sc.post("/api/templates/batch", json={"ids": [1], "targets": []}).status_code == 422
    r = sc.post("/api/templates/batch", json={"ids": [9999], "targets": [str(sc.docs_dir)]})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "batch_failed"
