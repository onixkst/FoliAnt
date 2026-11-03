from __future__ import annotations

import json
import socket
import subprocess
import sys
import time
import urllib.request
import warnings
from pathlib import Path

import pytest

warnings.filterwarnings("ignore", message=".*httpx.*starlette.*")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
DATA = ROOT / "tests" / "data"

from fastapi.testclient import TestClient  # noqa: E402

from app.config import COOKIE_NAME, AppConfig  # noqa: E402
from app.core.db import Database  # noqa: E402
from app.core.events import EventBus  # noqa: E402
from app.core.settings import SettingsStore  # noqa: E402
from app.core.tasks import TaskManager  # noqa: E402
from app.main import create_app  # noqa: E402


@pytest.fixture
def data_dir(tmp_path) -> Path:
    return tmp_path / "data"


@pytest.fixture
def cfg(data_dir) -> AppConfig:
    return AppConfig(data_dir=data_dir, dev=True)


@pytest.fixture
def client(cfg):
    """TestClient с запущенным lifespan и корректной cookie сессии."""
    app = create_app(cfg)
    with TestClient(app, base_url="http://127.0.0.1") as c:
        c.cookies.set(COOKIE_NAME, cfg.token)
        c.app_ = app
        yield c


@pytest.fixture
def engine(tmp_path):
    """Движок задач без HTTP: БД, шина, настройки, менеджер (нужен работающий event loop)."""
    db = Database(tmp_path / "t.db")
    bus = EventBus()
    settings = SettingsStore(db, bus)
    mgr = TaskManager(db, bus, settings, tmp_path / "logs")
    return mgr


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="session")
def _fake_ollama_proc():
    """Заглушка Ollama отдельным процессом (как в демо-режиме); общий процесс на все тесты."""
    proc = subprocess.Popen([sys.executable, str(ROOT / "tools" / "fake_ollama.py"), "--port", "0"],
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    port = json.loads(proc.stdout.readline())["port"]
    base = f"http://127.0.0.1:{port}"
    for _ in range(50):
        try:
            urllib.request.urlopen(f"{base}/api/version", timeout=1).read()
            break
        except OSError:
            time.sleep(0.1)
    yield base
    proc.kill()
    proc.wait(timeout=5)


@pytest.fixture
def fake_ollama(_fake_ollama_proc):
    """Адрес заглушки с чистым состоянием для каждого теста (ничего не загружено, настройки по умолчанию)."""
    post_json(f"{_fake_ollama_proc}/__control", {"reset": True})
    return _fake_ollama_proc


def post_json(url: str, obj: dict, timeout: float = 10) -> dict:
    req = urllib.request.Request(url, json.dumps(obj).encode("utf-8"), {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)
