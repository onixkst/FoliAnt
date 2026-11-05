"""Окно pywebview, нативные диалоги, перетаскивание файлов и выход.

API pywebview менялся между версиями (`webview.OPEN_DIALOG` → `webview.FileDialog.OPEN`), поэтому всё определяется
feature-detection'ом. Реальная проверка — на ПК (docs/CHECKLIST.md).

Перетаскивание: в pywebview (проверено по исходникам 6.2.1) полный путь файла НЕ виден из JS — он
добавляется только к событию, которое получает Python-обработчик, подписанный через
`window.dom.document.events.drop`. Поэтому обработчик живёт здесь и передаёт пути странице вызовом
`window.__foliantDrop([...])`.
"""
from __future__ import annotations

import inspect
import json
import logging
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from . import platform_win
from .window import WindowControl

log = logging.getLogger("foliant.desktop")
ASK_REPEAT_S = 8.0     # повторный щелчок по × за это время = «закрыть только окно»


class DesktopApi:
    """Методы доступны фронтенду как `window.pywebview.api.<имя>()`.

    ВАЖНО: pywebview при каждой загрузке страницы обходит ВСЕ публичные атрибуты этого объекта (без `_` в начале)
    рекурсивно. Публичный атрибут с объектом окна тянет за собой граф WinForms/.NET — обход занимал 15–20 секунд в потоке
    окна («FoliAnt (Not Responding)»). Поэтому всё служебное здесь приватное, а публичны только методы для JS:
    ping, pick_files, pick_folder, exit (проверяется тестом).
    """

    def __init__(self, control: WindowControl | None = None, on_quit: Callable[[], None] | None = None,
                 close_action: Callable[[], str] | None = None, icon: Path | None = None, title: str | None = None) -> None:
        self._window: Any = None
        self._icon = icon
        self._title = title
        self._taskbar: Any = None
        self._taskbar_backend: Any = None            # подставляется в тестах
        self._webview: Any = None
        self._control = control or WindowControl()
        self._on_quit = on_quit or (lambda: None)
        self._get_close_action = close_action or (lambda: "ask")
        self._asked_at = -1e9
        self._drop_registered = False

    def _bind(self, webview_module: Any, window: Any) -> None:
        self._webview = webview_module
        self._window = window
        self._control.attach("pywebview", close=self._destroy, ask=self._ask_in_page)

    def _destroy(self) -> None:
        self._window.destroy()

    # --- диалоги выбора файлов ----------------------------------------------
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
        res = self._window.create_file_dialog(self._dialog_type("OPEN"), allow_multiple=multiple,
                                             file_types=file_types)
        return [str(p) for p in (res or [])]

    def pick_folder(self) -> str | None:
        res = self._window.create_file_dialog(self._dialog_type("FOLDER"))
        return str(res[0]) if res else None

    # --- прогресс на панели задач ------------------------------------------------
    def set_progress(self, state: str, percent: float = 0.0) -> bool:
        """JS: `set_progress('normal', 42)` — полоса на значке в панели задач; `'none'` убирает её."""
        if not platform_win.is_windows() and self._taskbar_backend is None:
            return False
        if self._taskbar is None:
            self._taskbar = platform_win.TaskbarProgress(backend_factory=self._taskbar_backend)
        try:
            native = getattr(self._window, "native", None)
            hwnd = int(native.Handle.ToInt64()) if native is not None else 0
        except Exception:  # noqa: BLE001
            hwnd = 0
        return self._taskbar.update(hwnd or platform_win.find_window(self._title or ""), state, float(percent))

    # --- выход ----------------------------------------------------------------
    def exit(self, action: str) -> bool:
        """JS: `exit('quit')` — остановить программу; `exit('close_window')` — закрыть окно, программа работает в фоне."""
        if action == "quit":
            self._control.choice = "quit"
            threading.Thread(target=self._on_quit, daemon=True).start()
        elif action == "close_window":
            self._control.choice = "background"
            self._control.background = True
            self._destroy_later()
        else:
            return False
        return True

    def _destroy_later(self) -> None:
        threading.Thread(target=self._control.close, daemon=True).start()

    def _on_closing(self) -> bool:
        """Нажат × окна. False — отменить закрытие (будет показан диалог в странице)."""
        if self._control.choice in ("quit", "background"):
            return True
        action = self._get_close_action()
        if action == "ask":
            now = time.monotonic()
            if now - self._asked_at < ASK_REPEAT_S:      # диалог уже показан, а пользователь жмёт × снова
                self._control.choice = "background"
                self._control.background = True
                return True
            self._asked_at = now
            threading.Thread(target=self._control.ask, daemon=True).start()   # не из потока GUI: иначе взаимная блокировка
            return False
        if action == "quit":
            self._control.choice = "quit"
            threading.Thread(target=self._on_quit, daemon=True).start()
        else:
            self._control.choice = "background"
            self._control.background = True
        return True

    def _ask_in_page(self) -> None:
        self._window.evaluate_js("window.dispatchEvent(new CustomEvent('foliant-exit-request'))")

    # --- перетаскивание файлов ---------------------------------------------------
    def _apply_icon(self) -> None:
        """Значок окна на Windows: pywebview сам его не выставляет."""
        if self._icon is None:
            return
        try:
            native = getattr(self._window, "native", None)
            hwnd = int(native.Handle.ToInt64()) if native is not None else None
        except Exception:  # noqa: BLE001 — нет дескриптора, окно найдётся по заголовку
            hwnd = None
        platform_win.set_window_icon(self._icon, hwnd=hwnd, title=self._title)

    def _on_loaded(self) -> None:
        """Страница загружена: выставить значок и подписаться на drop на уровне документа (один раз)."""
        if self._drop_registered:
            return
        self._apply_icon()
        try:
            from webview.dom import DOMEventHandler  # type: ignore[import-not-found]
            self._window.dom.document.events.drop += DOMEventHandler(self._on_drop, True, False)
            self._drop_registered = True
        except Exception:  # noqa: BLE001 — старая версия без DOM API: перетаскивание недоступно, остаются кнопки
            log.warning("pywebview: DOM drop API недоступен, перетаскивание файлов отключено", exc_info=True)

    def _on_drop(self, event: dict[str, Any]) -> None:
        files = ((event.get("dataTransfer") or {}).get("files")) or []
        paths = [f["pywebviewFullPath"] for f in files if f.get("pywebviewFullPath")]
        self._window.evaluate_js(f"window.__foliantDrop && window.__foliantDrop({json.dumps(paths)})")


def run_webview(url: str, title: str, storage_path: Path, *, width: int = 1280, height: int = 800,
                min_size: tuple[int, int] = (1100, 700), debug: bool = False,
                api: DesktopApi | None = None, control: WindowControl | None = None,
                on_quit: Callable[[], None] | None = None, close_action: Callable[[], str] | None = None,
                icon: Path | None = None) -> bool:
    """Показать окно и дождаться закрытия. False — pywebview недоступен/не запустился."""
    try:
        import webview  # type: ignore[import-not-found]
    except Exception as exc:  # noqa: BLE001 — отсутствие пакета не ошибка, запасной режим
        log.info("pywebview недоступен: %r", exc)
        print("FoliAnt: pywebview не установлен — окно откроется в режиме Edge/Chrome. "
              "Для окна приложения и перетаскивания файлов: python -m pip install -r requirements.txt")
        return False
    api = api or DesktopApi(control, on_quit, close_action, icon, title)
    try:
        window = webview.create_window(title, url, js_api=api, width=width, height=height, min_size=min_size)
        api._bind(webview, window)
        window.events.closing += api._on_closing
        window.events.loaded += api._on_loaded
        storage_path.mkdir(parents=True, exist_ok=True)
        wanted = {"debug": debug, "private_mode": False, "storage_path": str(storage_path)}
        if icon is not None:
            wanted["icon"] = str(icon)          # используется только GTK/Qt-версиями pywebview
        accepted = set(inspect.signature(webview.start).parameters)
        webview.start(**{k: v for k, v in wanted.items() if k in accepted})
        api._control.detach()
        return True
    except Exception:  # noqa: BLE001
        log.exception("не удалось запустить окно pywebview")
        return False
