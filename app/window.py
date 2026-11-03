"""Управление окном приложения: закрыть окно, спросить пользователя о выходе, запомнить выбор.

Объект общий для сервера, лаунчера и pywebview-обёртки. Сами действия (`close`, `ask`) подставляет
тот, кто окно открыл (см. launcher.py и desktop.py).
"""
from __future__ import annotations

import logging
from collections.abc import Callable

log = logging.getLogger("doclens.window")

CHOICES = ("quit", "background")   # полный выход | окно закрыто, программа работает в фоне


class WindowControl:
    def __init__(self) -> None:
        self.mode = "none"                       # none | pywebview | app | browser
        self.choice: str | None = None           # что выбрал пользователь при закрытии окна
        self.background = False                  # окна нет, сервер работает
        self._close: Callable[[], None] | None = None
        self._ask: Callable[[], None] | None = None

    def attach(self, mode: str, close: Callable[[], None] | None = None, ask: Callable[[], None] | None = None) -> None:
        self.mode, self._close, self._ask = mode, close, ask
        self.background = False

    def detach(self) -> None:
        self._close = self._ask = None

    @property
    def can_close(self) -> bool:
        """Умеет ли программа сама закрыть окно (pywebview и Edge/Chrome --app; вкладку браузера — нет)."""
        return self._close is not None

    def close(self) -> bool:
        if self._close is None:
            return False
        try:
            self._close()
            return True
        except Exception:  # noqa: BLE001 — окно могло быть уже закрыто
            log.debug("close window failed", exc_info=True)
            return False

    def ask(self) -> bool:
        """Показать в окне диалог выхода (если окно умеет)."""
        if self._ask is None:
            return False
        try:
            self._ask()
            return True
        except Exception:  # noqa: BLE001
            log.debug("ask failed", exc_info=True)
            return False
