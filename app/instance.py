"""Единственный экземпляр: lock-файл с адресом живого сервера (data/instance.json)."""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from . import APP_SLUG

LOCK_NAME = "instance.json"


def lock_path(data_dir: Path) -> Path:
    return data_dir / LOCK_NAME


def read(data_dir: Path) -> dict[str, Any] | None:
    try:
        return json.loads(lock_path(data_dir).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def write(data_dir: Path, *, port: int, token: str, instance_id: str, pid: int) -> None:
    data_dir.mkdir(parents=True, exist_ok=True)
    lock_path(data_dir).write_text(
        json.dumps({"port": port, "token": token, "instance": instance_id, "pid": pid}), encoding="utf-8")


def remove(data_dir: Path, instance_id: str) -> None:
    info = read(data_dir)
    if info and info.get("instance") == instance_id:
        try:
            lock_path(data_dir).unlink()
        except OSError:
            pass


def url_for(info: dict[str, Any]) -> str:
    return f"http://127.0.0.1:{info['port']}/?token={info['token']}"


def find_running(data_dir: Path, timeout: float = 1.0) -> dict[str, Any] | None:
    """Вернуть данные живого экземпляра (отвечает на /api/ping) либо None."""
    info = read(data_dir)
    if not info:
        return None
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{info['port']}/api/ping", timeout=timeout) as r:
            data = json.load(r)
    except (OSError, ValueError, urllib.error.URLError, KeyError):
        return None
    if data.get("app") == APP_SLUG and data.get("instance") == info.get("instance"):
        return info
    return None
