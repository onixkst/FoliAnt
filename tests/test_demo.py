"""Демо-режим: подъём заглушки Ollama, переопределение настроек, раздельные данные, остановка процессов."""
from __future__ import annotations

import time

import psutil
import pytest
from fastapi.testclient import TestClient

from app.config import COOKIE_NAME, AppConfig
from app.demo import DemoRuntime
from app.main import create_app
from conftest import ROOT


@pytest.fixture
def demo_client(tmp_path):
    cfg = AppConfig(data_dir=tmp_path / "demo", demo=True)
    with TestClient(create_app(cfg), base_url="http://127.0.0.1") as c:
        c.cookies.set(COOKIE_NAME, cfg.token)
        yield c, cfg


def test_demo_flag_and_stubs_wired(demo_client):
    c, cfg = demo_client
    info = c.get("/api/system/info").json()
    assert info["demo"] is True
    assert c.get("/api/ollama/status").json()["state"] == "connected"
    s = c.get("/api/settings").json()
    assert s["values"]["ollama.url"].startswith("http://127.0.0.1:") and "ollama.url" in s["overrides"]
    assert s["values"]["docling.python"]


def test_demo_overrides_are_not_persisted(demo_client):
    c, cfg = demo_client
    rows = c.app.state.svc.db.query("SELECT key FROM settings")
    assert rows == []                                           # адреса заглушек в БД не попали


def test_demo_task_kind_available_and_runs(demo_client):
    c, _ = demo_client
    tid = c.post("/api/tasks", json={"kind": "demo.fake", "params": {"steps": 3, "step_seconds": 0.02}}).json()["task"]["id"]
    for _ in range(100):
        if c.get(f"/api/tasks/{tid}").json()["task"]["state"] == "done":
            break
        time.sleep(0.05)
    assert c.get(f"/api/tasks/{tid}").json()["task"]["state"] == "done"


def test_fake_ollama_process_is_stopped_on_shutdown(tmp_path):
    cfg = AppConfig(data_dir=tmp_path / "d", demo=True)
    with TestClient(create_app(cfg), base_url="http://127.0.0.1") as c:
        demo: DemoRuntime = c.app.state.svc.demo
        pid = demo.proc.pid
        assert psutil.pid_exists(pid)
    time.sleep(0.5)
    assert not psutil.pid_exists(pid) or psutil.Process(pid).status() == psutil.STATUS_ZOMBIE


def test_demo_runtime_start_failure_cleans_up(tmp_path, monkeypatch):
    rt = DemoRuntime(ROOT)
    monkeypatch.setattr("app.demo.sys.executable", "/bin/true")     # процесс, который ничего не печатает
    with pytest.raises(RuntimeError):
        rt.start(startup_timeout=1)
    assert rt.proc is None
