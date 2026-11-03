"""Окно pywebview и нативные диалоги (необязательное дополнение, п. 1.1 и 7.3–7.4 ТЗ).

API pywebview менялся между версиями (`webview.OPEN_DIALOG` → `webview.FileDialog.OPEN`),
поэтому всё определяется feature-detection'ом. Реальная проверка — на ПК
(VERIFY_ON_PC.md, пункты про pywebview).
"""
from __future__ import annotations

import inspect
import logging
from pathlib import Path
from typing import Any

log = logging.getLogger("doclens.desktop")


class DesktopApi:
    """Методы доступны фронтенду как `window.pywebview.api.<имя>()`."""

    def __init__(self) -> None:
        self.window: Any = None
        self._webview: Any = None

    def bind(self, webview_module: Any, window: Any) -> None:
        self._webview = webview_module
        self.window = window

    def _dialog_type(self, name: str) -> Any:
        wv = self._webview
        enum = getattr(wv, "FileDialog", None)          # новые версии
        if enum is not None and hasattr(enum, name):
            return getattr(enum, name)
        legacy = {"OPEN": "OPEN_DIALOG", "FOLDER": "FOLDER_DIALOG", "SAVE": "SAVE_DIALOG"}[name]
        return getattr(wv, legacy)                       # старые версии

    def ping(self) -> str:
        return "pong"

    def pick_files(self, exts: list[str] | None = None, multiple: bool = True) -> list[str]:
        file_types: tuple[str, ...] = ()
        if exts:
            patterns = ";".join(f"*.{e.lstrip('.')}" for e in exts)
            file_types = (f"Files ({patterns})",)
        res = self.window.create_file_dialog(self._dialog_type("OPEN"), allow_multiple=multiple,
                                             file_types=file_types)
        return [str(p) for p in (res or [])]

    def pick_folder(self) -> str | None:
        res = self.window.create_file_dialog(self._dialog_type("FOLDER"))
        return str(res[0]) if res else None


def run_webview(url: str, title: str, storage_path: Path, *, width: int = 1280, height: int = 800,
                min_size: tuple[int, int] = (1100, 700), debug: bool = False,
                api: DesktopApi | None = None) -> bool:
    """Показать окно и дождаться закрытия. False — pywebview недоступен/не запустился."""
    try:
        import webview  # type: ignore[import-not-found]
    except Exception as exc:  # noqa: BLE001 — отсутствие пакета не ошибка, запасной режим
        log.info("pywebview недоступен: %r", exc)
        return False
    api = api or DesktopApi()
    try:
        window = webview.create_window(title, url, js_api=api, width=width, height=height, min_size=min_size)
        api.bind(webview, window)
        storage_path.mkdir(parents=True, exist_ok=True)
        wanted = {"debug": debug, "private_mode": False, "storage_path": str(storage_path)}
        accepted = set(inspect.signature(webview.start).parameters)
        webview.start(**{k: v for k, v in wanted.items() if k in accepted})
        return True
    except Exception:  # noqa: BLE001
        log.exception("не удалось запустить окно pywebview")
        return False
