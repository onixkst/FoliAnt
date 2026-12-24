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


def test_e2e_core_scenario(tmp_path):
    node, env = _node_env()
    cfg = AppConfig(data_dir=tmp_path / "demo", demo=True)
    srv = ServerThread(cfg)
    srv.start()
    try:
        r = subprocess.run([node, str(ROOT / "tests" / "browser" / "e2e_core.js"), srv.url, str(DATA / "md")],
                           env=env, capture_output=True, text=True, timeout=180)
        assert r.returncode == 0 and "E2E core OK" in r.stdout, r.stdout + r.stderr
        srv.join(10)
        assert not srv.alive                      # «Закрыть программу полностью» остановил сервер
    finally:
        srv.stop()


def test_e2e_models_models_page(tmp_path):
    node, env = _node_env()
    cfg = AppConfig(data_dir=tmp_path / "demo", demo=True)
    srv = ServerThread(cfg)
    srv.start()
    try:
        fake = srv.app.state.svc.demo.ollama_url
        r = subprocess.run([node, str(ROOT / "tests" / "browser" / "e2e_models.js"), srv.url, fake],
                           env=env, capture_output=True, text=True, timeout=180)
        assert r.returncode == 0 and "E2E models OK" in r.stdout, r.stdout + r.stderr
    finally:
        srv.stop()


def test_e2e_docling_docling_page(tmp_path):
    node, env = _node_env()
    cfg = AppConfig(data_dir=tmp_path / "demo", demo=True)
    srv = ServerThread(cfg)
    srv.start()
    try:
        r = subprocess.run([node, str(ROOT / "tests" / "browser" / "e2e_docling.js"), srv.url, str(DATA / "pdf")],
                           env=env, capture_output=True, text=True, timeout=240)
        assert r.returncode == 0 and "E2E docling OK" in r.stdout, r.stdout + r.stderr
    finally:
        srv.stop()


def test_e2e_scan_search_and_viewer(tmp_path):
    import shutil

    from app.docling.docs import DocStore
    node, env = _node_env()
    cfg = AppConfig(data_dir=tmp_path / "demo", demo=True)
    srv = ServerThread(cfg)
    srv.start()
    try:
        md_dir = tmp_path / "Готовые md"
        src_dir = tmp_path / "Исходники"
        md_dir.mkdir()
        src_dir.mkdir()
        for name in ("ru_manual", "en_guide", "no_markers"):
            shutil.copy(DATA / "md" / f"{name}.md", md_dir / f"{name}.md")
        shutil.copy(DATA / "pdf" / "ru_manual.pdf", src_dir / "ru_manual.pdf")
        store = DocStore(srv.app.state.svc.db)
        for name, src, pages in (("ru_manual", src_dir / "ru_manual.pdf", 6), ("en_guide", None, 4), ("no_markers", None, None)):
            store.upsert(str(md_dir / f"{name}.md"), src_path=str(src) if src else None, sha256=None, src_size=None, src_mtime=None,
                         pages=pages, paginated=name != "no_markers", settings={}, quality={})
        shots = tmp_path / "shots"
        shots.mkdir()
        r = subprocess.run([node, str(ROOT / "tests" / "browser" / "e2e_scan.js"), srv.url, str(shots)],
                           env=env, capture_output=True, text=True, timeout=240)
        keep = os.environ.get("FOLIANT_SHOTS")
        if keep:
            os.makedirs(keep, exist_ok=True)
            for f in shots.glob("*.png"):
                shutil.copy(f, keep)
        assert r.returncode == 0 and "E2E scan OK" in r.stdout, r.stdout + r.stderr
    finally:
        srv.stop()


def test_textmatch_pure_logic_in_node():
    node = shutil.which("node")
    if not node:
        pytest.skip("нет Node")
    r = subprocess.run([node, str(ROOT / "tests" / "browser" / "textmatch.test.mjs")], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and "TEXTMATCH OK" in r.stdout, r.stdout + r.stderr


def test_e2e_rag_index_rag_hybrid_words(tmp_path):
    import shutil

    from app.docling.docs import DocStore
    node, env = _node_env()
    cfg = AppConfig(data_dir=tmp_path / "demo", demo=True)
    srv = ServerThread(cfg)
    srv.start()
    try:
        md_dir = tmp_path / "Готовые md"
        src_dir = tmp_path / "Исходники"
        md_dir.mkdir()
        src_dir.mkdir()
        for name in ("ru_manual", "en_guide", "no_markers"):
            shutil.copy(DATA / "md" / f"{name}.md", md_dir / f"{name}.md")
        shutil.copy(DATA / "pdf" / "ru_manual.pdf", src_dir / "ru_manual.pdf")
        store = DocStore(srv.app.state.svc.db)
        for name, src, pages in (("ru_manual", src_dir / "ru_manual.pdf", 6), ("en_guide", None, 4), ("no_markers", None, None)):
            store.upsert(str(md_dir / f"{name}.md"), src_path=str(src) if src else None, sha256=None, src_size=None, src_mtime=None,
                         pages=pages, paginated=name != "no_markers", settings={}, quality={})
        shots = tmp_path / "shots"
        shots.mkdir()
        r = subprocess.run([node, str(ROOT / "tests" / "browser" / "e2e_rag.js"), srv.url, str(shots)],
                           env=env, capture_output=True, text=True, timeout=300)
        keep = os.environ.get("FOLIANT_SHOTS")
        if keep:
            os.makedirs(keep, exist_ok=True)
            for f in shots.glob("*.png"):
                shutil.copy(f, keep)
        assert r.returncode == 0 and "E2E rag OK" in r.stdout, r.stdout + r.stderr
    finally:
        srv.stop()


def test_e2e_compare_compare_models(tmp_path):
    import shutil

    from app.docling.docs import DocStore
    node, env = _node_env()
    cfg = AppConfig(data_dir=tmp_path / "demo", demo=True)
    srv = ServerThread(cfg)
    srv.start()
    try:
        md_dir = tmp_path / "Готовые md"
        src_dir = tmp_path / "Исходники"
        md_dir.mkdir()
        src_dir.mkdir()
        for name in ("ru_manual", "en_guide", "no_markers"):
            shutil.copy(DATA / "md" / f"{name}.md", md_dir / f"{name}.md")
        shutil.copy(DATA / "pdf" / "ru_manual.pdf", src_dir / "ru_manual.pdf")
        store = DocStore(srv.app.state.svc.db)
        for name, src, pages in (("ru_manual", src_dir / "ru_manual.pdf", 6), ("en_guide", None, 4), ("no_markers", None, None)):
            store.upsert(str(md_dir / f"{name}.md"), src_path=str(src) if src else None, sha256=None, src_size=None, src_mtime=None,
                         pages=pages, paginated=name != "no_markers", settings={}, quality={})
        shots = tmp_path / "shots"
        shots.mkdir()
        r = subprocess.run([node, str(ROOT / "tests" / "browser" / "e2e_compare.js"), srv.url, str(shots)],
                           env=env, capture_output=True, text=True, timeout=300)
        keep = os.environ.get("FOLIANT_SHOTS")
        if keep:
            os.makedirs(keep, exist_ok=True)
            for f in shots.glob("*.png"):
                shutil.copy(f, keep)
        assert r.returncode == 0 and "E2E compare OK" in r.stdout, r.stdout + r.stderr
    finally:
        srv.stop()


def test_e2e_history_history_export_profiles(tmp_path):
    import shutil

    from app.docling.docs import DocStore
    node, env = _node_env()
    cfg = AppConfig(data_dir=tmp_path / "demo", demo=True)
    srv = ServerThread(cfg)
    srv.start()
    try:
        md_dir = tmp_path / "Готовые md"
        src_dir = tmp_path / "Исходники"
        md_dir.mkdir()
        src_dir.mkdir()
        for name in ("ru_manual", "en_guide", "no_markers"):
            shutil.copy(DATA / "md" / f"{name}.md", md_dir / f"{name}.md")
        shutil.copy(DATA / "pdf" / "ru_manual.pdf", src_dir / "ru_manual.pdf")
        store = DocStore(srv.app.state.svc.db)
        for name, src, pages in (("ru_manual", src_dir / "ru_manual.pdf", 6), ("en_guide", None, 4), ("no_markers", None, None)):
            store.upsert(str(md_dir / f"{name}.md"), src_path=str(src) if src else None, sha256=None, src_size=None, src_mtime=None,
                         pages=pages, paginated=name != "no_markers", settings={}, quality={})
        shots = tmp_path / "shots"
        shots.mkdir()
        r = subprocess.run([node, str(ROOT / "tests" / "browser" / "e2e_history.js"), srv.url, str(shots)],
                           env=env, capture_output=True, text=True, timeout=300)
        keep = os.environ.get("FOLIANT_SHOTS")
        if keep:
            os.makedirs(keep, exist_ok=True)
            for f in shots.glob("*.png"):
                shutil.copy(f, keep)
        assert r.returncode == 0 and "E2E history OK" in r.stdout, r.stdout + r.stderr
    finally:
        srv.stop()
