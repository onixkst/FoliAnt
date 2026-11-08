"""Надёжное завершение процесса (Windows: забытый python.exe держит папку программы).

Три слоя защиты вместе с Job Object (`platform_win.kill_children_on_exit`):
1. сторож `arm()` включается в момент **запроса выхода**, а не после остановки сервера — если зависнет сама остановка
   (задача, воркер, Ollama), процесс всё равно завершится;
2. `terminate_children()` явно завершает оставшиеся дочерние процессы (воркер Docling, окно), даже если задание не создалось
   (программа запущена из оболочки, уже находящейся в чужом задании);
3. в `start.log` пишется, что именно оставалось, — для разбора, если зависание повторится.
"""
from __future__ import annotations

import logging
import os
import threading
from collections.abc import Callable

from . import get_logger

log = get_logger("exit")
_armed: threading.Timer | None = None
_lock = threading.Lock()


def terminate_children(*, keep_ollama: bool = False, wait_s: float = 3.0) -> list[str]:
    """Завершить всех потомков текущего процесса. Возвращает описания (для журнала). `keep_ollama` — не трогать `ollama*`."""
    try:
        import psutil
    except ImportError:
        return []
    out: list[str] = []
    try:
        kids = psutil.Process(os.getpid()).children(recursive=True)
    except psutil.Error:
        return out
    victims = []
    for p in kids:
        try:
            name = p.name()
        except psutil.Error:
            continue
        if keep_ollama and name.lower().startswith("ollama"):
            continue
        victims.append(p)
        out.append(f"{name}:{p.pid}")
    for p in victims:
        try:
            p.terminate()
        except psutil.Error:
            pass
    _, alive = psutil.wait_procs(victims, timeout=wait_s)
    for p in alive:
        try:
            p.kill()
        except psutil.Error:
            pass
    if alive:
        psutil.wait_procs(alive, timeout=2.0)
    return out


def hard_exit(code: int = 0, *, keep_ollama: bool = False) -> None:
    """Завершить дочерние процессы и сам процесс немедленно (без финализаторов и ожидания потоков)."""
    try:
        killed = terminate_children(keep_ollama=keep_ollama, wait_s=1.5)
        log.warning("жёсткое завершение; прибиты дочерние процессы: %s", killed or "нет")
        logging.shutdown()
    finally:
        os._exit(code)


def arm(seconds: float = 25.0, exit_fn: Callable[[], None] | None = None, *, keep_ollama: Callable[[], bool] | None = None) -> bool:
    """Запустить сторож (один раз): через `seconds` процесс будет завершён принудительно. Повторный вызов ничего не делает."""
    global _armed
    with _lock:
        if _armed is not None:
            return False
        try:                                   # решение читаем сейчас: к моменту срабатывания база может быть уже закрыта
            keep = bool(keep_ollama and keep_ollama())
        except Exception:  # noqa: BLE001
            keep = False
        fn = exit_fn or (lambda: hard_exit(0, keep_ollama=keep))
        _armed = threading.Timer(seconds, fn)
        _armed.daemon = True
        _armed.start()
        log.info("сторож завершения включён: %.0f с", seconds)
        return True


def disarm() -> None:
    """Для тестов: отменить сторож."""
    global _armed
    with _lock:
        if _armed is not None:
            _armed.cancel()
            _armed = None
