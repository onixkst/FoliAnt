"""Сквозные проверки интерфейса в headless-браузере (Node + Playwright). Пропускаются, если их нет."""
from __future__ import annotations

import os
import shutil
import subprocess

import pytest

from app.config import AppConfig
from app.server import ServerThread
from conftest import DATA, ROOT

pytestmark = pytest.mark.browser


def _node_env():
    node = shutil.which("node")
    if not node:
        pytest.skip("нет Node")
    root = subprocess.run(["npm", "root", "-g"], capture_output=True, text=True).stdout.strip()
    env = {**os.environ, "NODE_PATH": root}
    ok = subprocess.run([node, "-e", "require('playwright')"], env=env, capture_output=True)
    if ok.returncode:
        pytest.skip("нет Playwright")
    return node, env


def test_e2e_m0_scenario(tmp_path):
    node, env = _node_env()
    cfg = AppConfig(data_dir=tmp_path / "demo", demo=True)
    srv = ServerThread(cfg)
    srv.start()
    try:
        r = subprocess.run([node, str(ROOT / "tests" / "browser" / "e2e_m0.js"), srv.url, str(DATA / "md")],
                           env=env, capture_output=True, text=True, timeout=180)
        assert r.returncode == 0 and "E2E M0 OK" in r.stdout, r.stdout + r.stderr
        srv.join(10)
        assert not srv.alive                      # «Закрыть программу полностью» остановил сервер
    finally:
        srv.stop()


def test_e2e_m1_models_page(tmp_path):
    node, env = _node_env()
    cfg = AppConfig(data_dir=tmp_path / "demo", demo=True)
    srv = ServerThread(cfg)
    srv.start()
    try:
        fake = srv.app.state.svc.demo.ollama_url
        r = subprocess.run([node, str(ROOT / "tests" / "browser" / "e2e_m1.js"), srv.url, fake],
                           env=env, capture_output=True, text=True, timeout=180)
        assert r.returncode == 0 and "E2E M1 OK" in r.stdout, r.stdout + r.stderr
    finally:
        srv.stop()


def test_e2e_m2_docling_page(tmp_path):
    node, env = _node_env()
    cfg = AppConfig(data_dir=tmp_path / "demo", demo=True)
    srv = ServerThread(cfg)
    srv.start()
    try:
        r = subprocess.run([node, str(ROOT / "tests" / "browser" / "e2e_m2.js"), srv.url, str(DATA / "pdf")],
                           env=env, capture_output=True, text=True, timeout=240)
        assert r.returncode == 0 and "E2E M2 OK" in r.stdout, r.stdout + r.stderr
    finally:
        srv.stop()
