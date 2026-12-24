"""Демо-режим: сервер сам поднимает заглушки Ollama и Docling-воркера (см. tools/)."""
from __future__ import annotations

import json
import queue
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

from .. import platform_win


class DemoRuntime:
    """Запускает `tools/fake_ollama.py` подпроцессом на свободном порту.

    Возвращает переопределения настроек, которые живут только в памяти и в БД не пишутся.
    """

    def __init__(self, root: Path):
        self.root = root
        self.proc: subprocess.Popen | None = None
        self.ollama_url: str | None = None
        self.worker_path = root / "tools" / "fake_docling_worker.py"

    def start(self, startup_timeout: float = 15.0) -> dict[str, Any]:
        script = self.root / "tools" / "fake_ollama.py"
        self.proc = subprocess.Popen(
            [sys.executable, str(script), "--port", "0"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL, env=platform_win.utf8_env(), **platform_win.hidden_popen_kwargs())
        q: queue.Queue[str] = queue.Queue()
        threading.Thread(target=lambda: q.put(self.proc.stdout.readline().decode("utf-8", "replace")),  # type: ignore[union-attr]
                         daemon=True).start()
        try:
            info = json.loads(q.get(timeout=startup_timeout))
        except (queue.Empty, ValueError) as exc:
            self.stop()
            raise RuntimeError("fake_ollama did not start") from exc
        self.ollama_url = f"http://127.0.0.1:{info['port']}"
        return {"ollama.url": self.ollama_url, "docling.python": sys.executable, "docling.worker": str(self.worker_path),
                "docling.offline": False}

    def info(self) -> dict[str, Any]:
        return {"ollama_url": self.ollama_url, "docling_worker": str(self.worker_path)}

    def stop(self) -> None:
        if self.proc is not None and self.proc.poll() is None:
            platform_win.kill_process_tree(self.proc.pid)
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                pass
        self.proc = None
