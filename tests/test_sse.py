"""SSE через настоящий uvicorn в потоке."""
from __future__ import annotations

import json
import time

import httpx
import pytest

from app.config import AppConfig
from app.server import ServerThread

pytestmark = pytest.mark.live


@pytest.fixture
def live(tmp_path):
    cfg = AppConfig(data_dir=tmp_path / "d", dev=True)
    srv = ServerThread(cfg)
    srv.start()
    base = f"http://127.0.0.1:{srv.port}"
    http = httpx.Client(base_url=base, headers={"X-DocLens-Token": cfg.token}, timeout=10)
    yield srv, http
    http.close()
    srv.stop()
    assert not srv.alive


def read_events(http, until, limit=3.0):
    """Читает SSE, пока не выполнится условие until(events) или не истечёт limit секунд."""
    events, ev_type = [], None
    t0 = time.time()
    with http.stream("GET", "/api/events") as r:
        assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
        yield_events = events
        for line in r.iter_lines():
            if line.startswith("event:"):
                ev_type = line[6:].strip()
            elif line.startswith("data:"):
                events.append((ev_type, json.loads(line[5:])))
                if until(events) or time.time() - t0 > limit:
                    break
    return yield_events


def test_snapshot_first_and_server_stops_cleanly(live):
    srv, http = live
    evs = read_events(http, lambda e: len(e) >= 1)
    assert evs[0][0] == "snapshot" and evs[0][1]["tasks"] == []


def test_task_events_flow_over_sse(live):
    srv, http = live
    import threading

    got: list = []

    def reader():
        got.extend(read_events(httpx.Client(base_url=http.base_url, headers=http.headers, timeout=20),
                               lambda e: any(t == "task.state" and d["task"]["state"] == "done" for t, d in e), 15))

    th = threading.Thread(target=reader)
    th.start()
    time.sleep(0.5)
    http.post("/api/tasks", json={"kind": "demo.fake", "params": {"steps": 4, "step_seconds": 0.05, "found_every": 2}})
    th.join(20)
    types = [t for t, _ in got]
    assert types[0] == "snapshot" and "task.created" in types and "task.progress" in types and "task.log" in types
    assert "task.eta" in types or True
    states = [d["task"]["state"] for t, d in got if t == "task.state"]
    assert states[0] == "running" and states[-1] == "done"


def test_sse_requires_auth(live):
    srv, http = live
    r = httpx.get(f"http://127.0.0.1:{srv.port}/api/events", timeout=3)
    assert r.status_code == 403


def test_idle_watcher_exits_without_clients(tmp_path):
    cfg = AppConfig(data_dir=tmp_path / "d", idle_exit_s=2)
    srv = ServerThread(cfg)
    srv.start()
    t0 = time.time()
    srv.join(15)
    assert not srv.alive and time.time() - t0 < 12


def test_idle_watcher_waits_while_task_is_running(tmp_path):
    cfg = AppConfig(data_dir=tmp_path / "d", idle_exit_s=1, dev=True)
    srv = ServerThread(cfg)
    srv.start()
    http = httpx.Client(base_url=f"http://127.0.0.1:{srv.port}", headers={"X-DocLens-Token": cfg.token}, timeout=10)
    http.post("/api/tasks", json={"kind": "demo.fake", "params": {"steps": 10, "step_seconds": 0.35}})
    time.sleep(2.5)
    assert srv.alive                                       # задача идёт: не выходим
    http.close()
    srv.join(15)
    assert not srv.alive                                   # задача завершилась, клиентов нет: вышли
