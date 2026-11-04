"""Параметры сравнения двух моделей (настройка `compare.options`)."""
from __future__ import annotations

from typing import Any

SAMPLE_MODES = ("all", "first", "random")
SPEC: dict[str, tuple[str, Any, float | None, float | None, tuple[str, ...] | None]] = {
    "sample_mode": ("enum", "random", None, None, SAMPLE_MODES),
    "n": ("int", 20, 1, 100_000, None),
    "seed": ("int", 1, 0, 2_147_483_647, None),
    "unload_between": ("bool", True, None, None, None),
    "final": ("bool", True, None, None, None),
}
DEFAULTS: dict[str, Any] = {k: v[1] for k, v in SPEC.items()}


class CompareOptionError(ValueError):
    def __init__(self, code: str, key: str, message: str = ""):
        super().__init__(message or f"{key}: {code}")
        self.code = code
        self.key = key


def validate(opts: dict[str, Any] | None) -> dict[str, Any]:
    out = dict(DEFAULTS)
    for k, v in (opts or {}).items():
        if k not in SPEC:
            continue
        typ, _, lo, hi, options = SPEC[k]
        if typ == "bool":
            if not isinstance(v, bool):
                raise CompareOptionError("bad_type", k, "ожидалось true/false")
        elif typ == "enum":
            if v not in options:
                raise CompareOptionError("bad_option", k, f"допустимо: {', '.join(options)}")
        else:
            if isinstance(v, bool) or not isinstance(v, int):
                raise CompareOptionError("bad_type", k, "ожидалось целое")
            if (lo is not None and v < lo) or (hi is not None and v > hi):
                raise CompareOptionError("out_of_range", k, f"от {lo} до {hi}")
        out[k] = v
    return out


def spec() -> dict[str, Any]:
    return {"defs": [{"key": k, "type": t, "default": d, "min": lo, "max": hi, "options": list(o) if o else None}
                     for k, (t, d, lo, hi, o) in SPEC.items()], "defaults": DEFAULTS}
