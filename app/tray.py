"""Значок в области уведомлений: показывается, пока программа работает в фоне без окна; пункты «Открыть окно» и «Выход»."""
from __future__ import annotations

import logging
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from . import platform_win

log = logging.getLogger("foliant.tray")

LABELS = {"ru": {"open": "Открыть окно", "quit": "Выход", "tip": "{name}: работает в фоне"},
          "en": {"open": "Open window", "quit": "Quit", "tip": "{name}: running in the background"}}


def reopen_window_command(root: Path) -> list[str]:
    """Команда нового процесса `start.py`: он находит работающий экземпляр и открывает окно к нему."""
    exe = Path(sys.executable)
    pythonw = exe.with_name("pythonw.exe")
    return [str(pythonw if platform_win.is_windows() and pythonw.exists() else exe), "-X", "utf8", str(root / "start.py")]


class TrayIcon:
    """Обёртка над pystray. Если pystray или Pillow не установлены, значок не создаётся (`start()` вернёт False)."""

    def __init__(self, name: str, icon_path: Path, *, lang: str = "ru", on_open: Callable[[], None], on_quit: Callable[[], None],
                 backend: Any = None, image_loader: Callable[[Path], Any] | None = None) -> None:
        self.name, self.icon_path, self.lang = name, icon_path, lang if lang in LABELS else "ru"
        self.on_open, self.on_quit = on_open, on_quit
        self._backend, self._image_loader = backend, image_loader
        self._icon: Any = None

    def _load(self) -> tuple[Any, Any]:
        backend = self._backend
        if backend is None:
            import pystray as backend  # type: ignore[import-not-found,no-redef]
        loader = self._image_loader
        if loader is None:
            from PIL import Image  # type: ignore[import-not-found]
            loader = Image.open
        return backend, loader(self.icon_path)

    def start(self) -> bool:
        if self._icon is not None:
            return True
        try:
            backend, image = self._load()
            labels = LABELS[self.lang]
            menu = backend.Menu(backend.MenuItem(labels["open"], lambda *_: self.on_open(), default=True),
                                backend.MenuItem(labels["quit"], lambda *_: self.on_quit()))
            self._icon = backend.Icon(self.name, image, labels["tip"].format(name=self.name), menu)
            self._icon.run_detached()
            return True
        except Exception as exc:  # noqa: BLE001 — нет библиотек или нет области уведомлений: программа работает и без значка
            log.info("значок в трее недоступен: %r", exc)
            self._icon = None
            return False

    def stop(self) -> None:
        icon, self._icon = self._icon, None
        if icon is not None:
            try:
                icon.stop()
            except Exception:  # noqa: BLE001
                log.debug("не удалось убрать значок из трея", exc_info=True)


def spawn_window(root: Path, popen: Callable[..., Any] = subprocess.Popen) -> bool:
    try:
        popen(reopen_window_command(root), cwd=str(root), **platform_win.hidden_popen_kwargs(breakaway=True))
        return True
    except OSError:
        log.exception("не удалось открыть окно из трея")
        return False
