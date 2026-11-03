"""Параметры запуска модели (п. 5.3–5.4 ТЗ): значения по умолчанию, диапазоны и пресеты — в одном месте.

Значение `None` у «редких» параметров = не передавать Ollama (действует значение по умолчанию модели).
Поэтому пресет «Сбалансировано» воспроизводит `scan_all.py`: тот передаёт только num_ctx, temperature и think=False.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

PARAMS_VERSION = 1


class ParamError(ValueError):
    def __init__(self, code: str, key: str, message: str = ""):
        super().__init__(message or f"{key}: {code}")
        self.code = code
        self.key = key


@dataclass(frozen=True)
class ParamDef:
    key: str
    type: str                     # int | float | str | bool | strlist
    default: Any
    min: float | None = None
    max: float | None = None
    nullable: bool = False        # None допустим (= не передавать)
    advanced: bool = False        # скрыт без переключателя «Расширенные настройки»
    where: str = "options"        # options — в поле options запроса; top — на верхнем уровне (keep_alive, think)
    step: float | None = None

    def to_dict(self) -> dict:
        return {"key": self.key, "type": self.type, "default": self.default, "min": self.min, "max": self.max,
                "nullable": self.nullable, "advanced": self.advanced, "where": self.where, "step": self.step}


PARAM_DEFS: tuple[ParamDef, ...] = (
    ParamDef("num_ctx", "int", 8192, 512, 1_048_576, step=1024),
    ParamDef("temperature", "float", 0.1, 0.0, 2.0, step=0.05),
    ParamDef("num_predict", "int", 1200, -1, 131_072, step=100),
    ParamDef("seed", "int", None, 0, 2_147_483_647, nullable=True),
    ParamDef("keep_alive", "str", "5m", where="top"),
    ParamDef("think", "bool", False, nullable=True, where="top"),
    ParamDef("top_p", "float", None, 0.0, 1.0, nullable=True, advanced=True, step=0.05),
    ParamDef("top_k", "int", None, 0, 1000, nullable=True, advanced=True),
    ParamDef("min_p", "float", None, 0.0, 1.0, nullable=True, advanced=True, step=0.01),
    ParamDef("repeat_penalty", "float", None, 0.5, 2.0, nullable=True, advanced=True, step=0.05),
    ParamDef("num_gpu", "int", None, 0, 999, nullable=True, advanced=True),
    ParamDef("num_thread", "int", None, 1, 256, nullable=True, advanced=True),
    ParamDef("num_batch", "int", None, 1, 8192, nullable=True, advanced=True),
    ParamDef("stop", "strlist", None, nullable=True, advanced=True),
)
BY_KEY = {d.key: d for d in PARAM_DEFS}
DEFAULTS: dict[str, Any] = {d.key: d.default for d in PARAM_DEFS}

# Пресеты поиска (п. 8.2 ТЗ). Ключи верхнего уровня `params` относятся к модели, `search` — к нарезке окон (этап M3).
PRESETS: dict[str, dict[str, Any]] = {
    "fast": {"params": {"num_ctx": 8192, "temperature": 0.1, "num_predict": 600},
             "search": {"window_size": 10000, "overlap": 500, "mode": "hybrid"}},
    "balanced": {"params": {"num_ctx": 8192, "temperature": 0.1, "num_predict": 1200},
                 "search": {"window_size": 10000, "overlap": 1500, "mode": "scan"}},
    "accurate": {"params": {"num_ctx": 8192, "temperature": 0.0, "num_predict": 1500},
                 "search": {"window_size": 6000, "overlap": 1500, "mode": "scan"}},
}
PRESET_KEYS = ("num_ctx", "temperature", "num_predict")

# Переменные сервера Ollama, влияющие на память (п. 5.5): допустимые значения
SERVER_ENV: dict[str, dict[str, Any]] = {
    "OLLAMA_FLASH_ATTENTION": {"type": "enum", "options": ["0", "1"]},
    "OLLAMA_KV_CACHE_TYPE": {"type": "enum", "options": ["f16", "q8_0", "q4_0"]},
    "OLLAMA_NUM_PARALLEL": {"type": "int", "min": 1, "max": 64},
    "OLLAMA_MAX_LOADED_MODELS": {"type": "int", "min": 1, "max": 16},
    "OLLAMA_MODELS": {"type": "path"},
}


def spec() -> dict[str, Any]:
    return {"version": PARAMS_VERSION, "defs": [d.to_dict() for d in PARAM_DEFS], "defaults": DEFAULTS,
            "presets": PRESETS, "preset_keys": list(PRESET_KEYS), "server_env": SERVER_ENV}


def _coerce(d: ParamDef, value: Any) -> Any:
    if value is None or value == "":
        if d.nullable:
            return None
        raise ParamError("required", d.key)
    if d.type == "bool":
        if isinstance(value, bool):
            return value
        raise ParamError("bad_type", d.key, "ожидалось true/false")
    if d.type == "strlist":
        if isinstance(value, str):
            value = [x for x in value.split("\n") if x != ""]
        if isinstance(value, list) and all(isinstance(x, str) for x in value):
            if len(value) > 16:
                raise ParamError("out_of_range", d.key, "не более 16 последовательностей")
            return value or None
        raise ParamError("bad_type", d.key)
    if d.type == "str":
        if isinstance(value, str) and value.strip():
            return value.strip()
        raise ParamError("bad_type", d.key)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ParamError("bad_type", d.key, "ожидалось число")
    if d.type == "int":
        if float(value) != int(value):
            raise ParamError("bad_type", d.key, "ожидалось целое")
        v: Any = int(value)
    else:
        v = float(value)
    if d.min is not None and v < d.min:
        raise ParamError("out_of_range", d.key, f"минимум {d.min}")
    if d.max is not None and v > d.max:
        raise ParamError("out_of_range", d.key, f"максимум {d.max}")
    return v


def validate_params(params: dict[str, Any] | None) -> dict[str, Any]:
    """Проверить набор параметров: неизвестные ключи отбрасываются, пропущенные берутся по умолчанию."""
    out = dict(DEFAULTS)
    for key, value in (params or {}).items():
        d = BY_KEY.get(key)
        if d is None:
            continue
        out[key] = _coerce(d, value)
    return out


def detect_preset(params: dict[str, Any]) -> str:
    """Имя пресета, которому соответствуют num_ctx/temperature/num_predict, иначе `custom`."""
    for name, preset in PRESETS.items():
        if all(params.get(k) == v for k, v in preset["params"].items()):
            return name
    return "custom"


def apply_preset(params: dict[str, Any], name: str) -> dict[str, Any]:
    if name not in PRESETS:
        raise ParamError("unknown_preset", name)
    return {**params, **PRESETS[name]["params"]}


def build_request(params: dict[str, Any], *, capabilities: list[str] | None = None) -> dict[str, Any]:
    """Параметры → части запроса Ollama: `options`, `keep_alive`, `think`.

    `think` отправляется только если модель его поддерживает (иначе Ollama отвечает ошибкой);
    если возможности модели неизвестны, передаём как есть.
    """
    p = validate_params(params)
    options = {d.key: p[d.key] for d in PARAM_DEFS if d.where == "options" and p[d.key] is not None}
    req: dict[str, Any] = {"options": options}
    if p.get("keep_alive"):
        req["keep_alive"] = p["keep_alive"]
    think = p.get("think")
    if think is not None and (capabilities is None or "thinking" in capabilities):
        req["think"] = think
    return req


def validate_server_env(env: dict[str, Any] | None) -> dict[str, str]:
    out: dict[str, str] = {}
    for key, value in (env or {}).items():
        rule = SERVER_ENV.get(key)
        if rule is None:
            raise ParamError("unknown_key", key)
        text = str(value).strip()
        if text == "":
            continue
        if rule["type"] == "enum" and text not in rule["options"]:
            raise ParamError("bad_option", key)
        if rule["type"] == "int":
            if not text.isdigit() or not (rule["min"] <= int(text) <= rule["max"]):
                raise ParamError("out_of_range", key)
        out[key] = text
    return out
