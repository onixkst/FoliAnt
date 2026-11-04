"""Параметры полного скана (п. 8.2 ТЗ): значения по умолчанию, диапазоны, проверка. Хранятся в настройке `scan.options`."""
from __future__ import annotations

from typing import Any

from . import prompts as PR


class ScanOptionError(ValueError):
    def __init__(self, code: str, key: str, message: str = ""):
        super().__init__(message or f"{key}: {code}")
        self.code = code
        self.key = key


UNITS = ("chars", "tokens")
FINAL_MODES = ("joined", "per_file", "none")
LANGS = ("off", "question", "ru", "en", "custom")
VIEWS = ("feed", "table", "linked")

# key: (type, default, min, max, options)
SPEC: dict[str, tuple[str, Any, float | None, float | None, tuple[str, ...] | None]] = {
    "window_size": ("int", 10000, 200, 2_000_000, None),
    "window_unit": ("enum", "chars", None, None, UNITS),
    "overlap": ("int", 1500, 0, 1_000_000, None),
    "glob": ("str", "*.md", None, None, None),
    "recursive": ("bool", True, None, None, None),
    "first": ("bool", False, None, None, None),
    "parallel": ("int", 1, 1, 16, None),
    "final_mode": ("enum", "joined", None, None, FINAL_MODES),
    "final_num_predict": ("int", 2000, 100, 131_072, None),
    "answer_lang": ("enum", "question", None, None, LANGS),
    "answer_lang_custom": ("str", "", None, None, None),
    "no_think": ("bool", True, None, None, None),
    "citations": ("bool", True, None, None, None),
    "citations_threshold": ("float", 0.90, 0.5, 1.0, None),
    "hide_unverified": ("bool", False, None, None, None),
    "none_words": ("str", "НЕТ", None, None, None),
    "max_windows": ("int", 0, 0, 10_000_000, None),
}
DEFAULTS: dict[str, Any] = {**{k: v[1] for k, v in SPEC.items()}, "prompts": {}}


def spec() -> dict[str, Any]:
    return {"defs": [{"key": k, "type": t, "default": d, "min": lo, "max": hi, "options": list(o) if o else None}
                     for k, (t, d, lo, hi, o) in SPEC.items()],
            "defaults": DEFAULTS, "prompt_keys": list(PR.PROMPT_KEYS), "prompt_defaults": PR.DEFAULTS,
            "placeholders": list(PR.PLACEHOLDERS)}


def _coerce(key: str, value: Any) -> Any:
    typ, _, lo, hi, opts = SPEC[key]
    if typ == "bool":
        if isinstance(value, bool):
            return value
        raise ScanOptionError("bad_type", key, "ожидалось true/false")
    if typ == "enum":
        if value in (opts or ()):
            return value
        raise ScanOptionError("bad_option", key, f"допустимо: {', '.join(opts or ())}")
    if typ == "str":
        if isinstance(value, str):
            return value.strip()
        raise ScanOptionError("bad_type", key, "ожидалась строка")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ScanOptionError("bad_type", key, "ожидалось число")
    if typ == "int":
        if float(value) != int(value):
            raise ScanOptionError("bad_type", key, "ожидалось целое")
        v: Any = int(value)
    else:
        v = float(value)
    if lo is not None and v < lo:
        raise ScanOptionError("out_of_range", key, f"минимум {lo}")
    if hi is not None and v > hi:
        raise ScanOptionError("out_of_range", key, f"максимум {hi}")
    return v


def validate(opts: dict[str, Any] | None) -> dict[str, Any]:
    out = dict(DEFAULTS)
    out["prompts"] = {}
    for k, v in (opts or {}).items():
        if k in SPEC:
            out[k] = _coerce(k, v)
        elif k == "prompts":
            if not isinstance(v, dict):
                raise ScanOptionError("bad_type", "prompts", "ожидался объект")
            out["prompts"] = {pk: pv for pk, pv in v.items()
                              if pk in PR.PROMPT_KEYS and isinstance(pv, str) and pv.strip() and pv != PR.DEFAULTS[pk]}
    if out["overlap"] >= out["window_size"]:
        raise ScanOptionError("overlap_ge_window", "overlap", "перекрытие должно быть меньше окна")
    return out


def apply_preset(opts: dict[str, Any], search: dict[str, Any]) -> dict[str, Any]:
    """Применить часть `search` пресета (window_size / overlap) — режим пресета в M3 не меняется."""
    out = dict(opts)
    for k in ("window_size", "overlap"):
        if k in search:
            out[k] = search[k]
    return out
