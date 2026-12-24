"""Название и версия программы — единственный источник для кода, интерфейса, сообщений консоли и сборки."""
import logging
import re

APP_NAME = "FoliAnt"
__version__ = "1.0.0"

# Производные значения: менять их вручную не нужно.
APP_SLUG = re.sub(r"[^a-z0-9]+", "-", APP_NAME.lower()).strip("-") or "app"   # для имён логгеров, cookie, заголовков, форматов файлов
APP_TAG = f"{APP_NAME}@{__version__}"                                           # префикс сообщений консоли: «Название@Версия: …»


def get_logger(part: str = "") -> logging.Logger:
    """Логгер программы: корневой («slug») или дочерний («slug.part») — так все сообщения попадают в общий обработчик."""
    return logging.getLogger(f"{APP_SLUG}.{part}" if part else APP_SLUG)
