"""Горячие клавиши: действия, комбинации по умолчанию и проверка пользовательских назначений."""
from __future__ import annotations

import re
from typing import Any

ACTIONS = ("search.run", "ui.close", "nav.palette")
DEFAULTS: dict[str, str] = {"search.run": "Ctrl+Enter", "ui.close": "Escape", "nav.palette": "Ctrl+K"}

_KEY = r"(?:[A-Z0-9]|F(?:[1-9]|1[0-2])|Enter|Escape|Space|Tab|Arrow(?:Up|Down|Left|Right)|Home|End|PageUp|PageDown|Backspace|Delete|[/.,;'\[\]\\=`-])"
_COMBO = re.compile(rf"^(?:Ctrl\+)?(?:Alt\+)?(?:Shift\+)?(?:Meta\+)?{_KEY}$")
_BARE_OK = re.compile(r"^(?:Escape|F(?:[1-9]|1[0-2]))$")


def validate(value: Any) -> dict[str, str]:
    """Пустая строка отключает действие. Комбинация без модификатора допустима только для Escape и F1–F12:
    иначе перестал бы работать обычный ввод текста."""
    if not isinstance(value, dict):
        raise ValueError("ожидался объект {действие: комбинация}")
    out = dict(DEFAULTS)
    for action, combo in value.items():
        if action not in ACTIONS:
            raise ValueError(f"неизвестное действие: {action}")
        if not isinstance(combo, str):
            raise ValueError(f"{action}: ожидалась строка")
        if combo and not (_COMBO.match(combo) and ("+" in combo or _BARE_OK.match(combo))):
            raise ValueError(f"{action}: недопустимая комбинация «{combo}»")
        out[action] = combo
    used = [c for c in out.values() if c]
    if len(used) != len(set(used)):
        raise ValueError("одна комбинация назначена нескольким действиям")
    return out
