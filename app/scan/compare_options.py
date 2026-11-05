"""Параметры сравнения моделей и настроек (настройка `compare.options`): сторона A — основные параметры запуска,
сторона B — модель B с переопределениями параметров, до двух дополнительных сторон C и D."""
from __future__ import annotations

from typing import Any

from ..ollama import params as P

SAMPLE_MODES = ("all", "first", "random")
MAX_EXTRA = 2                                         # стороны C и D
LABELS = ("A", "B", "C", "D")
SPEC: dict[str, tuple[str, Any, float | None, float | None, tuple[str, ...] | None]] = {
    "sample_mode": ("enum", "random", None, None, SAMPLE_MODES),
    "n": ("int", 20, 1, 100_000, None),
    "seed": ("int", 1, 0, 2_147_483_647, None),
    "unload_between": ("bool", True, None, None, None),
    "final": ("bool", True, None, None, None),
}
DEFAULTS: dict[str, Any] = {**{k: v[1] for k, v in SPEC.items()}, "params_b": {}, "extra": []}


class CompareOptionError(ValueError):
    def __init__(self, code: str, key: str, message: str = ""):
        super().__init__(message or f"{key}: {code}")
        self.code = code
        self.key = key


def _overrides(value: Any, key: str) -> dict[str, Any]:
    """Только заданные параметры модели (без подстановки значений по умолчанию), проверенные обычными правилами."""
    if not isinstance(value, dict):
        raise CompareOptionError("bad_type", key, "ожидался объект параметров")
    try:
        checked = P.validate_params(value)
    except P.ParamError as exc:
        raise CompareOptionError(exc.code, f"{key}.{exc.key}", str(exc)) from exc
    return {k: checked[k] for k in value if k in checked}


def validate(opts: dict[str, Any] | None) -> dict[str, Any]:
    out = {**DEFAULTS, "params_b": {}, "extra": []}
    for k, v in (opts or {}).items():
        if k == "params_b":
            out[k] = _overrides(v, k)
            continue
        if k == "extra":
            if not isinstance(v, list) or len(v) > MAX_EXTRA:
                raise CompareOptionError("bad_type", k, f"ожидался список не длиннее {MAX_EXTRA}")
            out[k] = [{"llm": str(x.get("llm") or "").strip(), "params": _overrides(x.get("params") or {}, f"{k}.params")}
                      for x in v if isinstance(x, dict)]
            continue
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


def sides(llm_a: str, llm_b: str, opt: dict[str, Any]) -> list[dict[str, Any]]:
    """Стороны сравнения по порядку: A (основные параметры), B (модель B + `params_b`), затем C и D из `extra`."""
    out = [{"label": "A", "llm": llm_a, "params": {}}, {"label": "B", "llm": llm_b, "params": dict(opt.get("params_b") or {})}]
    for label, x in zip(LABELS[2:], opt.get("extra") or []):
        out.append({"label": label, "llm": x["llm"], "params": dict(x.get("params") or {})})
    return out


def duplicate_sides(items: list[dict[str, Any]]) -> bool:
    """True, если у двух сторон одна и та же модель при одних и тех же параметрах (сравнивать нечего)."""
    keys = [(i["llm"], tuple(sorted(i["params"].items()))) for i in items]
    return len(set(keys)) != len(keys)


def spec() -> dict[str, Any]:
    return {"defs": [{"key": k, "type": t, "default": d, "min": lo, "max": hi, "options": list(o) if o else None}
                     for k, (t, d, lo, hi, o) in SPEC.items()], "defaults": DEFAULTS, "max_extra": MAX_EXTRA}
