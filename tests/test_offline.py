"""M7 / п. 14 ТЗ: программа работает без интернета — любая попытка внешнего соединения ловится на уровне сокетов."""
from __future__ import annotations

import ipaddress
import json
import socket
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import ROOT, post_json
from test_compare import cbody, compare  # noqa: F401
from test_docling_tasks import wait_task
from test_rag_engine import RAG, build_index, search  # noqa: F401
from test_scan_engine import QUESTION, body, run, sc  # noqa: F401

LOOPBACK = {"localhost", "127.0.0.1", "::1", "0.0.0.0", "testserver", ""}


def is_local(host) -> bool:
    host = host if isinstance(host, str) else (host.decode() if isinstance(host, bytes) else str(host))
    if host in LOOPBACK or host.startswith("127."):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


@pytest.fixture
def no_internet(monkeypatch):
    """Любой коннект/резолв нелокального адреса записывается и превращается в ошибку (как при отключённой сети)."""
    attempts: list[str] = []
    real_connect, real_gai = socket.socket.connect, socket.getaddrinfo

    def connect(self, address):
        if isinstance(address, tuple) and not is_local(address[0]):
            attempts.append(f"connect {address[0]}:{address[1] if len(address) > 1 else ''}")
            raise OSError("сеть отключена в тесте")
        return real_connect(self, address)

    def gai(host, *a, **kw):
        if host is not None and not is_local(host):
            attempts.append(f"resolve {host}")
            raise socket.gaierror("сеть отключена в тесте")
        return real_gai(host, *a, **kw)

    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket, "getaddrinfo", gai)
    return attempts


def test_guard_itself_catches_external_connections(no_internet):
    with pytest.raises(OSError):
        socket.create_connection(("example.com", 443), timeout=1)
    with pytest.raises(OSError):
        socket.socket().connect(("93.184.216.34", 80))
    assert len(no_internet) == 2 and all(a.startswith(("resolve", "connect")) for a in no_internet)


def test_every_feature_works_without_internet(sc, no_internet):
    """Скан, RAG/гибрид/слова, сравнение, экспорт, профили, диагностика, просмотрщик, история — ни одной внешней попытки соединения."""
    sc.put("/api/settings", json={"values": {"models.embed": "bge-m3:latest", "rag.options": RAG}})
    tid, v = run(sc)
    assert v["state"] == "done"
    build_index(sc)
    assert search(sc, "rag", rag={"top_k": 3})[1]["state"] == "done"
    assert search(sc, "hybrid", rag={"hybrid_top_k": 3})[1]["state"] == "done"
    assert search(sc, "words", "напряжение питания")[1]["state"] == "done"
    ctid, cv = compare(sc, compare={"sample_mode": "first", "n": 2})
    assert cv["state"] == "done"
    assert sc.post(f"/api/export/{tid}", json={"format": "xlsx"}).status_code == 200 and sc.post(f"/api/export/{tid}", json={"format": "md"}).status_code == 200
    assert sc.post("/api/profiles", json={"name": "p"}).status_code == 201 and sc.get("/api/profiles/suggest").status_code == 200
    assert "## Система" in sc.get("/api/diagnostics/report").json()["text"]
    assert sc.get("/api/system/licenses/text").status_code == 200 and sc.get("/api/system/memory").status_code == 200
    assert sc.get("/api/templates").status_code == 200 and sc.get("/api/tasks").status_code == 200
    assert sc.post(f"/api/history/{tid}/reopen").status_code == 200
    assert sc.get("/api/gpu").status_code == 200
    assert no_internet == []                                                    # ни DNS, ни соединений наружу


def test_docling_conversion_runs_offline_and_worker_gets_offline_flags(sc, monkeypatch, tmp_path, no_internet):
    import shutil
    from conftest import DATA
    from test_docling_tasks import FAKE, fake_opts, scan_items
    fake_opts(monkeypatch)
    src = tmp_path / "src"
    src.mkdir()
    shutil.copy(DATA / "pdf" / "en_guide.pdf", src / "en_guide.pdf")
    out = tmp_path / "out"
    sc.put("/api/settings", json={"values": {"docling.python": sys.executable, "docling.worker": FAKE, "docling.output_dir": str(out),
                                             "docling.keep_warm_min": 0, "docling.offline": True}})
    items = sc.post("/api/docling/scan", json={"path": str(src)}).json()
    r = sc.post("/api/docling/convert", json={"items": [{"path": f["path"], "root": items["root"], "pages": f["pages"]} for f in items["files"]]})
    assert r.status_code == 201, r.text
    assert wait_task(sc, r.json()["task"]["id"])["state"] == "done" and (out / "en_guide.md").exists()
    env = sc.app_.state.svc.docling.env_extra()
    assert env["HF_HUB_OFFLINE"] == "1" and env["TRANSFORMERS_OFFLINE"] == "1"
    sc.put("/api/settings", json={"values": {"docling.offline": False}})
    assert sc.app_.state.svc.docling.env_extra() == {}
    assert no_internet == []


def test_server_listens_only_on_loopback_in_a_real_process(tmp_path):
    """Настоящий процесс start.py: сокет прослушивания — 127.0.0.1, сеть ему не нужна (проверка V13 из verify_env — тем же способом)."""
    import psutil
    import urllib.request
    data = tmp_path / "d"
    proc = subprocess.Popen([sys.executable, str(ROOT / "start.py"), "--demo", "--no-window", "--data-dir", str(data), "--idle-exit", "5"],
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8")
    try:
        url = proc.stdout.readline().strip()
        base, token = url.split("/?token=")
        urllib.request.urlopen(urllib.request.Request(f"{base}/api/system/info", headers={"X-DocLens-Token": token}), timeout=10).read()
        procs = [psutil.Process(proc.pid)]
        procs += procs[0].children(recursive=True)
        listening = {(c.laddr.ip, c.laddr.port) for p in procs for c in p.net_connections(kind="inet") if c.status == psutil.CONN_LISTEN}
        assert listening and all(ip == "127.0.0.1" for ip, _ in listening), listening
        remote = [c.raddr.ip for p in procs for c in p.net_connections(kind="inet") if c.raddr and not ipaddress.ip_address(c.raddr.ip).is_loopback]
        assert remote == []
    finally:
        if proc.poll() is None:
            proc.terminate()
            proc.wait(10)


def test_verify_env_offline_audit_check_passes_here():
    import verify_env
    verify_env.RESULTS.clear()
    verify_env.c_offline_audit()
    r = {x["code"]: x for x in verify_env.RESULTS}["V13"]
    assert r["status"] == "OK" and "слушает" in r["detail"] and "исходящих соединений: 0" in r["detail"], r


def test_static_files_reference_no_external_hosts_and_csp_forbids_them(client):
    csp = client.get("/").headers["content-security-policy"]
    assert "default-src 'self'" in csp and "http" not in csp and "*" not in csp.replace("'self'", "")
    for page in ("/", "/js/main.js", "/css/app.css"):
        txt = client.get(page).text
        assert "https://" not in txt and "http://" not in txt.replace("http://www.w3.org", "")


sys.path.insert(0, str(ROOT / "tools"))
