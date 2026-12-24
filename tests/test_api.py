"""HTTP API: безопасность (токен, Host, CSP), настройки, задачи, файловый браузер."""
from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient

from app.config import COOKIE_NAME, TOKEN_HEADER


def test_api_requires_token(cfg):
    from app.main import create_app
    with TestClient(create_app(cfg), base_url="http://127.0.0.1") as c:
        assert c.get("/api/system/info").status_code == 403
        assert c.get("/api/settings").status_code == 403
        assert c.get("/").status_code == 403 and "Access denied" in c.get("/").text
        c.cookies.set(COOKIE_NAME, "wrong")
        assert c.get("/api/system/info").status_code == 403
        assert c.get("/api/system/info", headers={TOKEN_HEADER: cfg.token}).status_code == 200


def test_ping_is_public_and_minimal(cfg):
    from app.main import create_app
    with TestClient(create_app(cfg), base_url="http://127.0.0.1") as c:
        r = c.get("/api/ping")
        assert r.status_code == 200 and set(r.json()) == {"app", "version", "instance"}


def test_token_in_url_sets_httponly_samesite_cookie(cfg):
    from app.main import create_app
    with TestClient(create_app(cfg), base_url="http://127.0.0.1") as c:
        r = c.get(f"/?token={cfg.token}", follow_redirects=False)
        assert r.status_code == 302 and r.headers["location"] == "/"
        cookie = r.headers["set-cookie"]
        assert COOKIE_NAME in cookie and "HttpOnly" in cookie and "SameSite=Strict" in cookie
        assert c.get("/", follow_redirects=True).status_code == 200      # теперь по cookie
        c.cookies.clear()
        assert c.get("/?token=bad", follow_redirects=False).status_code == 403


@pytest.mark.parametrize("host", ["evil.example.com", "127.0.0.1.evil.com", "10.0.0.5:80"])
def test_bad_host_rejected(cfg, host):
    from app.main import create_app
    with TestClient(create_app(cfg), base_url="http://127.0.0.1") as c:
        c.cookies.set(COOKIE_NAME, cfg.token)
        assert c.get("/api/system/info", headers={"Host": host}).status_code == 400


@pytest.mark.parametrize("host", ["127.0.0.1:5555", "localhost:5555", "localhost"])
def test_good_hosts(client, host):
    assert client.get("/api/system/info", headers={"Host": host}).status_code == 200


def test_security_headers_everywhere(client):
    for path in ("/", "/api/system/info", "/js/main.js", "/api/nope"):
        r = client.get(path)
        assert r.headers["content-security-policy"].startswith("default-src 'self'"), path
        assert r.headers["x-content-type-options"] == "nosniff"
    assert "no-store" in client.get("/api/system/info").headers["cache-control"]
    csp = client.get("/").headers["content-security-policy"]
    assert "unsafe-inline" not in csp and "'unsafe-eval'" not in csp
    assert "script-src 'self' 'wasm-unsafe-eval'" in csp                 # только WebAssembly (pdf.js), не обычный eval
    assert "http://" not in csp and "https://" not in csp          # никаких внешних источников


def test_js_served_with_javascript_mime(client):
    assert "javascript" in client.get("/js/main.js").headers["content-type"]
    assert "css" in client.get("/css/app.css").headers["content-type"]


def test_system_info(client):
    d = client.get("/api/system/info").json()
    assert d["name"] == "FoliAnt" and d["fts5"] is True and d["demo"] is False
    assert d["schema_version"] >= 1


def test_settings_api(client):
    assert client.get("/api/settings").json()["values"]["ui.theme"] == "system"
    r = client.put("/api/settings", json={"values": {"ui.theme": "dark"}})
    assert r.status_code == 200 and r.json()["values"]["ui.theme"] == "dark"
    r = client.put("/api/settings", json={"values": {"ui.theme": "pink"}})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "bad_option"
    assert client.get("/api/settings").json()["values"]["ui.theme"] == "dark"
    assert client.delete("/api/settings/ui.theme").json()["values"]["ui.theme"] == "system"
    assert client.delete("/api/settings/nope").status_code == 404
    assert {d["key"] for d in client.get("/api/settings/schema").json()["definitions"]} >= {"ui.language"}


def test_i18n_endpoint(client):
    for lang in ("ru", "en"):
        d = client.get(f"/api/i18n/{lang}").json()
        assert d["lang"] == lang and d["ui"]["nav.search"] and "num_ctx" in d["help"]
    assert client.get("/api/i18n/de").status_code == 404


def _wait(client, tid, states, timeout=10):
    end = time.time() + timeout
    while time.time() < end:
        v = client.get(f"/api/tasks/{tid}").json()["task"]
        if v["state"] in states:
            return v
        time.sleep(0.05)
    raise AssertionError(v["state"])


def test_task_api_lifecycle(client):
    assert {"kind": "demo.fake", "heavy": True, "resumable": True, "supports_retry_failed": True} in \
        client.get("/api/task-kinds").json()["kinds"]
    r = client.post("/api/tasks", json={"kind": "demo.fake", "params": {"steps": 40, "step_seconds": 0.05}})
    assert r.status_code == 201
    tid = r.json()["task"]["id"]
    assert client.post(f"/api/tasks/{tid}/pause").json()["task"]["pausing"] is True
    _wait(client, tid, {"paused"})
    assert client.post(f"/api/tasks/{tid}/pause").status_code == 409
    client.post(f"/api/tasks/{tid}/resume")
    client.post(f"/api/tasks/{tid}/cancel")
    v = _wait(client, tid, {"canceled"})
    assert v["state"] == "canceled"
    assert client.get("/api/tasks", params={"state": "canceled"}).json()["tasks"][0]["id"] == tid
    assert client.post("/api/tasks", json={"kind": "nope"}).status_code == 404
    assert client.get("/api/tasks/zzz").status_code == 404
    assert client.get(f"/api/tasks/{tid}/log").json()["log"]
    assert client.post(f"/api/tasks/{tid}/retry").status_code == 200
    client.post(f"/api/tasks/{client.get('/api/tasks').json()['tasks'][0]['id']}/cancel")


def test_demo_task_not_registered_without_demo_or_dev(tmp_path):
    from app.config import AppConfig
    from app.main import create_app
    cfg = AppConfig(data_dir=tmp_path / "d")
    with TestClient(create_app(cfg), base_url="http://127.0.0.1") as c:
        c.cookies.set(COOKIE_NAME, cfg.token)
        kinds = {k["kind"] for k in c.get("/api/task-kinds").json()["kinds"]}
        assert "demo.fake" not in kinds and {"docling.convert", "docling.redo_pages"} <= kinds     # демо-вид — только в demo/dev
        assert c.post("/api/tasks", json={"kind": "demo.fake"}).status_code == 404


def test_fs_api(client, tmp_path):
    root = tmp_path / "Папка с пробелами и кириллицей"
    (root / "sub").mkdir(parents=True)
    (root / "a.pdf").write_bytes(b"%PDF")
    (root / "b.txt").write_text("x")
    (root / ".hidden.md").write_text("x")
    (root / "sub" / "c.md").write_text("x")
    d = client.get("/api/fs/list", params={"path": str(root)}).json()
    assert [e["name"] for e in d["entries"]] == ["sub", "a.pdf", "b.txt"]       # папки первыми, скрытые скрыты
    d = client.get("/api/fs/list", params={"path": str(root), "exts": "pdf,md"}).json()
    assert [e["name"] for e in d["entries"]] == ["sub", "a.pdf"]
    d = client.get("/api/fs/list", params={"path": str(root), "show_hidden": True}).json()
    assert ".hidden.md" in [e["name"] for e in d["entries"]]
    d = client.get("/api/fs/list", params={"path": str(root), "dirs_only": True}).json()
    assert [e["name"] for e in d["entries"]] == ["sub"]
    assert client.get("/api/fs/list", params={"path": str(root / "nope")}).status_code == 404
    assert client.get("/api/fs/list", params={"path": str(root / "a.pdf")}).status_code == 400
    assert client.get("/api/fs/stat", params={"path": str(root / "a.pdf")}).json()["size"] == 4
    assert client.get("/api/fs/stat", params={"path": str(root / "zz")}).json()["exists"] is False
    roots = client.get("/api/fs/roots").json()
    assert roots["drives"] and "recent" in roots


def test_fs_recent_paths(client, tmp_path):
    for i in range(25):
        client.post("/api/fs/recent", json={"paths": [str(tmp_path / f"f{i}")], "kind": "folder"})
    recent = client.get("/api/fs/roots").json()["recent"]
    assert len(recent) == 20 and recent[0]["path"].endswith("f24")                 # последние первыми, лимит 20
    client.put("/api/settings", json={"values": {"recents.enabled": False}})
    client.post("/api/fs/recent", json={"paths": ["/x"], "kind": "folder"})
    assert client.get("/api/fs/roots").json()["recent"] == []                      # запоминание выключено
    client.put("/api/settings", json={"values": {"recents.enabled": True}})
    assert client.delete("/api/fs/recent").json() == {"recent": []}
    assert client.get("/api/fs/roots").json()["recent"] == []
