"""Словари интерфейса (RU/EN). Плоские ключи; множественные формы — суффиксы .one/.few/.many/.other."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

SUPPORTED_LANGS = ("ru", "en")
DEFAULT_LANG = "ru"
PLURAL_SUFFIXES = ("zero", "one", "two", "few", "many", "other")
_PLURAL_RE = re.compile(r"^(?P<base>.+)\.(?:" + "|".join(PLURAL_SUFFIXES) + r")$")


def plural_base(key: str) -> str:
    """`files.count.few` -> `files.count`; ключ без суффикса возвращается как есть."""
    m = _PLURAL_RE.match(key)
    return m.group("base") if m else key


def normalize_keys(keys: set[str]) -> set[str]:
    """Набор ключей с учётом различий в числе форм (ru: 4 формы, en: 2)."""
    return {plural_base(k) for k in keys}


def load_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict):
        raise ValueError(f"{path}: ожидался объект JSON")
    return data


def load_lang(i18n_dir: Path, lang: str) -> dict[str, Any]:
    if lang not in SUPPORTED_LANGS:
        raise KeyError(lang)
    return {
        "lang": lang,
        "ui": load_json(i18n_dir / f"{lang}.json"),
        "help": load_json(i18n_dir / f"help.{lang}.json"),
    }
