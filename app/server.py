"""Запуск uvicorn в фоновом потоке на свободном порту loopback."""
from __future__ import annotations

import socket
import threading
import time

import uvicorn

from . import exitguard
from .config import AppConfig
from .main import create_app


class ServerThread:
    def __init__(self, cfg: AppConfig):
        self.cfg = cfg
        self.app = create_app(cfg)
        self.app.state.request_exit = self.request_exit
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1 if cfg.port else 0)
        self._sock.bind((cfg.host, cfg.port))   # cfg.host всегда 127.0.0.1
        self.port = self._sock.getsockname()[1]
        # log_config=None: логи настраивает start.py; штатная конфигурация uvicorn обращается к sys.stdout.isatty(),
        # а у pythonw.exe (запуск без консоли) стандартных потоков нет
        config = uvicorn.Config(self.app, log_config=None, log_level="warning", access_log=False, lifespan="on",
                                loop="asyncio", timeout_graceful_shutdown=3)
        self.server = uvicorn.Server(config)
        self._thread = threading.Thread(target=self._run, name="uvicorn", daemon=True)
        self.error: BaseException | None = None
        self.hard_exit_s: float | None = None     # start.py задаёт: сторож принудительного выхода включается при запросе выхода

    @property
    def url(self) -> str:
        return f"http://{self.cfg.host}:{self.port}/?token={self.cfg.token}"

    def _run(self) -> None:
        try:
            self.server.run(sockets=[self._sock])
        except BaseException as exc:  # noqa: BLE001
            self.error = exc

    def start(self, timeout: float = 30.0) -> None:
        self._thread.start()
        deadline = time.monotonic() + timeout
        while not self.server.started:
            if self.error or not self._thread.is_alive():
                raise RuntimeError(f"сервер не запустился: {self.error!r}")
            if time.monotonic() > deadline:
                raise TimeoutError("сервер не запустился вовремя")
            time.sleep(0.05)

    def request_exit(self) -> None:
        if self.hard_exit_s:
            svc = getattr(self.app.state, "svc", None)
            exitguard.arm(self.hard_exit_s, keep_ollama=lambda: bool(svc and not svc.settings.get("ollama.stop_on_exit")))
        self.app.state.window.close()                 # закрыть окно (pywebview / Edge --app), если оно есть
        svc = getattr(self.app.state, "svc", None)
        if svc is not None:
            svc.bus.close_all()
        self.server.should_exit = True

    def join(self, timeout: float | None = None) -> None:
        self._thread.join(timeout)

    @property
    def alive(self) -> bool:
        return self._thread.is_alive()

    def stop(self, timeout: float = 15.0) -> None:
        self.request_exit()
        self.join(timeout)
