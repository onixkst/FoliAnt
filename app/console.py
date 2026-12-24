"""Вывод в консоль и журнал в едином виде «Название@Версия: сообщение»."""
from __future__ import annotations

import logging
import sys
from typing import TextIO

from . import APP_TAG

FILE_FORMAT = "%(asctime)s " + APP_TAG + " %(levelname)s %(name)s: %(message)s"


def say(message: str, *, file: TextIO | None = None, flush: bool = False) -> None:
    """Напечатать сообщение с префиксом программы (по умолчанию в stdout)."""
    print(f"{APP_TAG}: {message}", file=file if file is not None else sys.stdout, flush=flush)


class ConsoleFormatter(logging.Formatter):
    """Строка консоли: «Название@Версия: текст»; для предупреждений и ошибок — «Название@Версия: [WARNING] текст»."""

    def __init__(self) -> None:
        super().__init__("%(message)s")

    def format(self, record: logging.LogRecord) -> str:
        level = f"[{record.levelname}] " if record.levelno >= logging.WARNING else ""
        return f"{APP_TAG}: {level}{super().format(record)}"


def file_formatter() -> logging.Formatter:
    """Формат файла журнала: время, название и версия программы, уровень, источник."""
    return logging.Formatter(FILE_FORMAT)
