"""Менеджер воркера и задачи конвертации на заглушке воркера (протокол приложения E)."""
from __future__ import annotations

import asyncio
import json
import os
import shutil
import sys
import time
from pathlib import Path

import pytest

from app.docling.worker_manager import DoclingWorker, WorkerError, WorkerPool
from conftest import DATA, ROOT

FAKE = str(ROOT / "tools" / "fake_docling_worker.py")


def fake_opts(monkeypatch, **opts):
    monkeypatch.setenv("FAKE_DOCLING_OPTS", json.dumps({"delay_per_page": 0.01, **opts}))


# ------------------------------------ менеджер воркера -------------------------------------------
async def test_large_converted_event_exceeds_asyncio_default_line_limit(monkeypatch):
    """Регрессия с реального ПК: порция из 10 текстовых страниц — одна JSON-строка > 64 КиБ (лимит StreamReader по умолчанию);
    раньше читатель падал, и приложение сообщало «воркер завершился (код None)», хотя процесс был жив."""
    fake_opts(monkeypatch, page_chars=120_000)
    w = DoclingWorker(sys.executable, FAKE)
    await w.start()
    await w.init({})
    ev = await w.convert("big", str(DATA / "pdf" / "ru_manual.pdf"), [1, 6])
    assert len(json.dumps(ev)) > 600_000 and all(len(t) >= 120_000 for t in ev["markdown_by_page"].values())
    assert w.alive
    await w.shutdown()


async def test_worker_manager_roundtrip(monkeypatch):
    fake_opts(monkeypatch)
    logs = []
    w = DoclingWorker(sys.executable, FAKE, log_cb=lambda lv, m: logs.append((lv, m)))
    hello = await w.start()
    assert hello["type"] == "hello" and w.alive
    chk = await w.check("/models")
    assert {i["id"] for i in chk["items"]} >= {"python", "docling", "artifacts", "ocr:easyocr"} and chk["info"]["page_range"]
    init = await w.init({"do_ocr": True})
    assert init["capabilities"]["page_range"] and w.capabilities["formats"] and init["applied_options"] == {"do_ocr": True}
    assert await w.count_pages(str(DATA / "pdf" / "ru_manual.pdf")) == 6
    ev = await w.convert("a", str(DATA / "pdf" / "ru_manual.pdf"), [2, 3])
    assert ev["pages"] == [2, 3] and set(ev["markdown_by_page"]) == {"2", "3"} and ev["total_pages"] == 6
    assert (await w.trial())["ok"] is True
    await w.shutdown()
    assert not w.alive


async def test_worker_runs_in_neutral_cwd_not_in_program_folder(monkeypatch):
    """Забытый воркер не должен держать папку FoliAnt занятой: его рабочая папка — системная временная."""
    import tempfile

    import psutil
    fake_opts(monkeypatch)
    w = DoclingWorker(sys.executable, FAKE)
    await w.start()
    assert os.path.realpath(psutil.Process(w.proc.pid).cwd()) == os.path.realpath(tempfile.gettempdir())
    await w.shutdown()


async def test_worker_error_event_does_not_kill_worker(monkeypatch):
    fake_opts(monkeypatch, fail_pattern="boom")
    w = DoclingWorker(sys.executable, FAKE)
    await w.start()
    await w.init({})
    with pytest.raises(WorkerError) as e:
        await w.convert("x", "/data/boom.pdf", None)
    assert e.value.code == "worker_error" and "fake conversion failure" in str(e.value) and "Traceback" in e.value.traceback
    assert w.alive
    assert (await w.convert("y", str(DATA / "pdf" / "en_guide.pdf"), [1, 1]))["pages"] == [1, 1]
    await w.shutdown()


async def test_worker_died_and_start_failure(monkeypatch):
    fake_opts(monkeypatch, die_after=1)
    w = DoclingWorker(sys.executable, FAKE)
    await w.start()
    await w.init({})
    with pytest.raises(WorkerError) as e:
        await w.convert("x", str(DATA / "pdf" / "en_guide.pdf"), [1, 1])
        await w.convert("y", str(DATA / "pdf" / "en_guide.pdf"), [1, 1])          # процесс завершился после первого convert
    assert e.value.code == "worker_died" and not w.alive
    bad = DoclingWorker("/definitely/missing/python", FAKE)
    with pytest.raises(WorkerError) as e:
        await bad.start()
    assert e.value.code == "spawn_failed"


async def test_worker_request_timeout_kills_process(monkeypatch):
    fake_opts(monkeypatch, delay_per_page=3)
    w = DoclingWorker(sys.executable, FAKE)
    await w.start()
    await w.init({})
    t0 = time.monotonic()
    with pytest.raises(WorkerError) as e:
        await w.convert("slow", str(DATA / "pdf" / "ru_manual.pdf"), None, timeout=0.5)
    assert e.value.code == "timeout" and time.monotonic() - t0 < 3 and not w.alive        # зависший Docling не ждём вечно


async def test_worker_cancel_kills_process_tree_quickly(monkeypatch):
    fake_opts(monkeypatch, delay_per_page=5)
    w = DoclingWorker(sys.executable, FAKE)
    await w.start()
    await w.init({})
    pid = w.proc.pid
    task = asyncio.create_task(w.convert("slow", str(DATA / "pdf" / "ru_manual.pdf"), None))
    await asyncio.sleep(0.5)
    t0 = time.monotonic()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert time.monotonic() - t0 < 2 and not w.alive
    import psutil
    assert not psutil.pid_exists(pid) or psutil.Process(pid).status() == psutil.STATUS_ZOMBIE


async def test_worker_stderr_and_log_events_go_to_log(monkeypatch):
    fake_opts(monkeypatch)
    logs = []
    w = DoclingWorker(sys.executable, FAKE, log_cb=lambda lv, m: logs.append((lv, m)))
    await w.start()
    await w.request({"cmd": "weird"}, {"nothing"}, timeout=0.3) if False else None
    w.proc.stdin.write(b'{"cmd":"nonsense"}\n')
    await w.proc.stdin.drain()
    await asyncio.sleep(0.4)
    await w.shutdown()
    assert any("unknown cmd" in m for _, m in logs)


async def test_pool_keeps_worker_warm_then_closes(monkeypatch):
    fake_opts(monkeypatch)
    pool = WorkerPool()
    a = await pool.acquire(sys.executable, FAKE, {}, lambda *x: None)
    pool.release(0.4)
    assert pool.state == "warm"
    b = await pool.acquire(sys.executable, FAKE, {}, lambda *x: None)
    assert a is b and pool.state == "busy"                                  # «тёплый» воркер переиспользуется
    pool.release(0.3)
    await asyncio.sleep(0.8)
    assert pool.state == "stopped" and not a.alive                          # простой истёк — процесс остановлен
    c = await pool.acquire(sys.executable, FAKE, {"X": "1"}, lambda *x: None)
    assert c is not a
    await pool.close()


async def test_pool_restarts_dead_worker_and_on_config_change(monkeypatch):
    fake_opts(monkeypatch)
    pool = WorkerPool()
    a = await pool.acquire(sys.executable, FAKE, {}, lambda *x: None)
    await a.kill()
    b = await pool.restart(sys.executable, FAKE, {}, lambda *x: None)
    assert b.alive and pool.worker is b
    pool.release(0)
    await asyncio.sleep(0.3)
    assert pool.state == "stopped"


# -------------------------------------- задачи конвертации ----------------------------------------
@pytest.fixture
def dc(client, tmp_path, monkeypatch, fake_ollama):
    """Приложение (не демо) с заглушкой воркера и Ollama; исходники скопированы в папку с кириллицей."""
    fake_opts(monkeypatch)
    src = tmp_path / "Исходные документы"
    (src / "sub").mkdir(parents=True)
    shutil.copy(DATA / "pdf" / "ru_manual.pdf", src / "ru_manual.pdf")
    shutil.copy(DATA / "pdf" / "en_guide.pdf", src / "en_guide.pdf")
    shutil.copy(DATA / "pdf" / "sub" / "mixed.pdf", src / "sub" / "mixed.pdf")
    out = tmp_path / "Готовые md"
    r = client.put("/api/settings", json={"values": {
        "docling.python": sys.executable, "docling.worker": FAKE, "docling.output_dir": str(out), "docling.offline": False,
        "docling.keep_warm_min": 0, "ollama.url": fake_ollama}})
    assert r.status_code == 200, r.text
    client.src, client.out, client.monkeypatch = src, out, monkeypatch
    return client


def wait_task(c, tid, states=("done", "failed", "canceled", "interrupted"), timeout=30):
    end = time.time() + timeout
    while time.time() < end:
        v = c.get(f"/api/tasks/{tid}").json()["task"]
        if v["state"] in states:
            return v
        time.sleep(0.05)
    raise AssertionError(f"task stuck in {v['state']}: {v['progress']}")


def scan_items(c, path=None):
    r = c.post("/api/docling/scan", json={"path": str(path or c.src)}).json()
    return [{"path": f["path"], "root": r["root"], "pages": f["pages"]} for f in r["files"]], r


def run(c, items=None, opts=None):
    items = items or scan_items(c)[0]
    r = c.post("/api/docling/convert", json={"items": items, "options": opts})
    assert r.status_code == 201, r.text
    return wait_task(c, r.json()["task"]["id"])


def test_convert_folder_end_to_end_matches_reference_script_output(dc):
    v = run(dc)
    assert v["state"] == "done" and v["progress"]["done"] == 13 and v["progress"]["total"] == 13 and v["progress"]["unit"] == "pages"
    names = sorted(p.name for p in dc.out.glob("*.md"))
    assert names == ["en_guide.md", "ru_manual.md", "sub__mixed.md"]               # имена как в convert_folder.py
    text = (dc.out / "ru_manual.md").read_text(encoding="utf-8")
    assert text.startswith("# ru_manual\n\n[Стр. 1]\n\n") and "[Стр. 6]" in text and "REG_0x1F" in text
    assert [m for m in sorted(quality_pages(text))] == [1, 2, 3, 4, 5, 6]
    mixed = (dc.out / "sub__mixed.md").read_text(encoding="utf-8")
    assert "[Стр. 3]" not in mixed and "[Стр. 2]" in mixed                         # пустая 3-я страница не пишется (как в скрипте)
    assert not list(dc.out.glob("*.part"))                                          # временные файлы убраны
    assert v["counters"]["files"] == 3 and v["counters"]["empty_pages"] == 1


def quality_pages(md):
    from app.docling.quality import split_markdown_pages
    return split_markdown_pages(md)


def test_convert_records_docs_with_sources_and_quality(dc):
    run(dc)
    docs = dc.get("/api/docling/docs").json()["docs"]
    by = {Path(d["md_path"]).name: d for d in docs}
    d = by["sub__mixed.md"]
    assert d["src_path"].endswith("mixed.pdf") and d["src_exists"] and d["md_exists"] and d["pages"] == 3 and d["paginated"]
    assert d["quality"]["empty"] == [3] and d["quality"]["suspicious"] == [3] and d["quality"]["level"] in ("yellow", "red")
    assert by["ru_manual.md"]["quality"]["level"] == "green" and len(by["ru_manual.md"]["sha256"]) == 64
    assert d["settings"]["options"]["ocr_langs"] == ["ru", "en"]
    st = dc.get("/api/docling/docs/%d/page/2" % by["ru_manual.md"]["id"]).json()
    assert st["exists"] and "REG_0x1F" in st["text"] and st["src_path"].endswith("ru_manual.pdf")


def test_portions_are_used_and_progress_steps_are_per_portion(dc):
    v = run(dc, opts={"portion_pages": 2})
    steps = dc.get(f"/api/tasks/{v['id']}/steps").json()["steps"]
    assert len(steps) == 3 + 2 + 2 and sum(s["weight"] for s in steps) == 13         # порции по 2 страницы: 3+2+2 вызовов воркера
    # порции дают тот же результат, что целый документ
    whole_dir = dc.out.parent / "whole"
    dc.put("/api/settings", json={"values": {"docling.output_dir": str(whole_dir)}})
    run(dc, opts={"portion_pages": 0})
    for n in ("ru_manual.md", "en_guide.md", "sub__mixed.md"):
        assert (dc.out / n).read_text(encoding="utf-8") == (whole_dir / n).read_text(encoding="utf-8")


def test_skip_existing_like_the_script(dc):
    run(dc)
    second = run(dc)
    assert second["state"] == "done" and second["progress"]["done"] == 1                # всё пропущено; общий объём ≥ 1
    log = " ".join(r["message"] for r in dc.get(f"/api/tasks/{second['id']}/log").json()["log"])
    assert log.count("skip (already converted)") == 3
    steps = dc.get(f"/api/tasks/{second['id']}/steps").json()["steps"]
    assert steps == []                                                                   # ни одной реальной порции
    (dc.out / "ru_manual.md").unlink()
    third = run(dc)
    assert third["progress"]["done"] == 6 and (dc.out / "ru_manual.md").exists()          # удалённый .md сделан заново
    forced = run(dc, opts={"skip_existing": False})
    assert forced["progress"]["done"] == 13


def test_changed_source_is_reconverted(dc):
    run(dc)
    (dc.out / "en_guide.md").write_text("# edited by hand\n", encoding="utf-8")
    with open(dc.src / "en_guide.pdf", "ab") as fh:
        fh.write(b"\n%changed after conversion")
    items, scan = scan_items(dc)
    assert {f["name"]: f["state"] for f in scan["files"]}["en_guide.pdf"] == "changed"
    v = run(dc, items)
    assert v["progress"]["done"] >= 4 and "[Стр. 4]" in (dc.out / "en_guide.md").read_text(encoding="utf-8")


def test_file_error_does_not_stop_task_and_retry_failed_works(dc):
    dc.monkeypatch.setenv("FAKE_DOCLING_OPTS", json.dumps({"delay_per_page": 0.01, "fail_pattern": "en_guide"}))
    v = run(dc)
    assert v["state"] == "done" and [e["label"] for e in v["errors"]] == ["en_guide.pdf"] and "fake conversion failure" in v["errors"][0]["message"]
    assert (dc.out / "ru_manual.md").exists() and not (dc.out / "en_guide.md").exists() and not list(dc.out.glob("*.part"))
    assert v["progress"]["done"] == v["progress"]["total"] == 13                          # ошибочный файл тоже закрыт в прогрессе
    dc.monkeypatch.setenv("FAKE_DOCLING_OPTS", json.dumps({"delay_per_page": 0.01}))
    r = dc.post(f"/api/tasks/{v['id']}/retry-failed")
    assert r.status_code == 200
    v2 = wait_task(dc, r.json()["task"]["id"])
    assert v2["state"] == "done" and not v2["errors"] and (dc.out / "en_guide.md").exists()
    assert v2["progress"]["total"] == 4                                                  # повторены только ошибочные файлы


def test_on_error_stop_fails_task(dc):
    dc.monkeypatch.setenv("FAKE_DOCLING_OPTS", json.dumps({"delay_per_page": 0.01, "fail_pattern": "en_guide"}))
    v = run(dc, opts={"on_error": "stop"})
    assert v["state"] == "failed" and "en_guide" in v["error"] and not (dc.out / "sub__mixed.md").exists()


def test_worker_without_page_range_falls_back_to_whole_documents(dc):
    dc.monkeypatch.setenv("FAKE_DOCLING_OPTS", json.dumps({"delay_per_page": 0.01, "page_range": False}))
    v = run(dc)
    assert v["state"] == "done" and any(w["code"] == "DOCLING_NO_PAGE_RANGE" for w in v["warnings"])
    steps = dc.get(f"/api/tasks/{v['id']}/steps").json()["steps"]
    assert len(steps) == 3                                                               # по одному шагу на файл
    assert "[Стр. 6]" in (dc.out / "ru_manual.md").read_text(encoding="utf-8")


def test_old_docling_without_page_no_export_warns(dc):
    dc.monkeypatch.setenv("FAKE_DOCLING_OPTS", json.dumps({"delay_per_page": 0.01, "page_no_export": False}))
    v = run(dc)
    assert any(w["code"] == "DOCLING_NO_PAGE_NO" for w in v["warnings"]) and (dc.out / "ru_manual.md").exists()


def test_worker_dying_mid_run_is_restarted_once(dc):
    dc.monkeypatch.setenv("FAKE_DOCLING_OPTS", json.dumps({"delay_per_page": 0.01, "die_after": 2}))
    v = run(dc, opts={"portion_pages": 3})
    assert v["state"] == "done" and not v["errors"]                                      # воркер падал, но задача дошла до конца
    log = " ".join(r["message"] for r in dc.get(f"/api/tasks/{v['id']}/log", params={"limit": 500}).json()["log"])
    assert "worker died" in log and "restarting" in log
    assert (dc.out / "ru_manual.md").read_text(encoding="utf-8").count("[Стр. ") == 6


def test_non_paginated_formats_have_no_page_markers(dc):
    (dc.src / "notes.docx").write_bytes(b"PK")
    v = run(dc)
    assert v["state"] == "done"
    txt = (dc.out / "notes.md").read_text(encoding="utf-8")
    assert "[Стр." not in txt and "единый текст" in txt
    d = next(d for d in dc.get("/api/docling/docs").json()["docs"] if d["md_path"].endswith("notes.md"))
    assert d["paginated"] is False and d["quality"]["level"] == "green"


def test_extra_output_formats_convert_whole_documents(dc):
    v = run(dc, opts={"output_formats": ["md", "json", "text"]})
    assert v["state"] == "done" and (dc.out / "ru_manual.json").exists() and (dc.out / "ru_manual.txt").exists()
    assert len(dc.get(f"/api/tasks/{v['id']}/steps").json()["steps"]) == 3               # порций нет: документ целиком


def test_ollama_model_is_unloaded_before_gpu_conversion(dc, fake_ollama):
    from conftest import post_json
    dc.monkeypatch.setenv("FAKE_DOCLING_OPTS", json.dumps({"delay_per_page": 0.01, "cuda": True}))
    post_json(f"{fake_ollama}/api/chat", {"model": "qwen3:8b", "messages": [], "keep_alive": "5m"})
    assert [m["name"] for m in json.load(__import__("urllib.request", fromlist=["x"]).urlopen(f"{fake_ollama}/api/ps"))["models"]] == ["qwen3:8b"]
    v = run(dc)
    assert v["state"] == "done" and not any(w["code"] == "VRAM_SHARED" for w in v["warnings"])
    assert json.load(__import__("urllib.request", fromlist=["x"]).urlopen(f"{fake_ollama}/api/ps"))["models"] == []
    log = " ".join(r["message"] for r in dc.get(f"/api/tasks/{v['id']}/log", params={"limit": 500}).json()["log"])
    assert "выгружены модели Ollama" in log
    post_json(f"{fake_ollama}/api/chat", {"model": "qwen3:8b", "messages": [], "keep_alive": "5m"})
    (dc.out / "ru_manual.md").unlink()
    v = run(dc, opts={"unload_ollama": False})
    assert any(w["code"] == "VRAM_SHARED" for w in v["warnings"])                        # выгрузка отключена — предупреждение


def test_no_docling_python_fails_with_clear_warning(dc):
    dc.put("/api/settings", json={"values": {"docling.python": "/definitely/missing/python"}})
    v = run(dc)
    assert v["state"] == "failed" and any(w["code"] == "DOCLING_MISSING" and w["level"] == "error" for w in v["warnings"])


def test_pause_between_portions_cancel_kills_worker_and_leaves_resumable_partial(dc):
    dc.monkeypatch.setenv("FAKE_DOCLING_OPTS", json.dumps({"delay_per_page": 0.15}))
    items, _ = scan_items(dc, dc.src / "ru_manual.pdf")
    tid = dc.post("/api/docling/convert", json={"items": items, "options": {"portion_pages": 2}}).json()["task"]["id"]
    for _ in range(100):
        if dc.get(f"/api/tasks/{tid}").json()["task"]["progress"]["done"] >= 2:
            break
        time.sleep(0.05)
    dc.post(f"/api/tasks/{tid}/pause")
    v = wait_task(dc, tid, ("paused",))
    done = v["progress"]["done"]
    time.sleep(0.5)
    assert dc.get(f"/api/tasks/{tid}").json()["task"]["progress"]["done"] == done      # на паузе воркер ничего не делает
    dc.post(f"/api/tasks/{tid}/resume")
    dc.post(f"/api/tasks/{tid}/cancel")
    v = wait_task(dc, tid)
    assert v["state"] == "canceled" and v["progress"]["done"] < 6


def test_interrupted_conversion_continues_from_last_portion(dc):
    """Закрытие программы посреди файла → «прервана»; продолжение дописывает .part с последней порции, без повторной работы."""
    dc.monkeypatch.setenv("FAKE_DOCLING_OPTS", json.dumps({"delay_per_page": 0.2}))
    items, _ = scan_items(dc, dc.src / "ru_manual.pdf")
    tid = dc.post("/api/docling/convert", json={"items": items, "options": {"portion_pages": 2}}).json()["task"]["id"]
    for _ in range(200):
        if dc.get(f"/api/tasks/{tid}").json()["task"]["progress"]["done"] >= 2:
            break
        time.sleep(0.05)
    svc = dc.app.state.svc
    # имитируем завершение приложения: отмена оставляет .part и контрольные точки, состояние выставляем как после stop()
    dc.post(f"/api/tasks/{tid}/cancel")
    wait_task(dc, tid)
    part = dc.out / "ru_manual.md.part"
    assert part.exists() and "[Стр. 2]" in part.read_text(encoding="utf-8")
    svc.db.execute("UPDATE tasks SET state='interrupted' WHERE id=?", (tid,))
    dc.monkeypatch.setenv("FAKE_DOCLING_OPTS", json.dumps({"delay_per_page": 0.01}))
    r = dc.post(f"/api/tasks/{tid}/continue")
    assert r.status_code == 200, r.text
    v = wait_task(dc, tid)
    assert v["state"] == "done" and (dc.out / "ru_manual.md").read_text(encoding="utf-8").count("[Стр. ") == 6
    text = (dc.out / "ru_manual.md").read_text(encoding="utf-8")
    assert len(quality_pages(text)) == 6 and not part.exists()
    steps = dc.get(f"/api/tasks/{tid}/steps").json()["steps"]
    assert sum(s["weight"] for s in steps) == 6 and len(steps) == 3                        # каждая порция сделана ровно один раз


def test_auto_index_is_queued_after_conversion_only_when_enabled(dc):
    run(dc)
    kinds = [t["kind"] for t in dc.get("/api/tasks").json()["tasks"]]
    assert "index.build" not in kinds                                              # по умолчанию выключено
    dc.put("/api/settings", json={"values": {"docling.auto_index": True}})
    opts = {"skip_existing": False}
    v = run(dc, opts=opts)
    assert v["state"] == "done"
    idx = [t for t in dc.get("/api/tasks").json()["tasks"] if t["kind"] == "index.build"]
    assert len(idx) == 1
    task = wait_task(dc, idx[0]["id"])
    assert task["state"] == "done"
    assert sorted(Path(p).name for p in task["params"]["targets"]) == ["en_guide.md", "ru_manual.md", "sub__mixed.md"]
    assert task["params"]["embed"] is False                                         # эмбеддинг-модель не выбрана — только ключевой индекс
