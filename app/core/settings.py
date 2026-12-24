"""Настройки: единый реестр определений (тип, значение по умолчанию, диапазон) + хранилище в SQLite.

Определения — единственное место со значениями по умолчанию и допустимыми
диапазонами. Страница «Настройки» строится по `schema()`.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from ..docling import options as DO
from ..ollama import params as P
from ..rag import options as RO
from ..scan import compare_options as CMP
from ..scan import options as SO
from . import hotkeys as HK
from .db import Database, dumps, loads
from .events import EventBus


class SettingError(ValueError):
    def __init__(self, code: str, key: str, message: str):
        super().__init__(message)
        self.code = code
        self.key = key


@dataclass(frozen=True)
class SettingDef:
    key: str
    type: str                       # enum | bool | int | float | str | json
    default: Any
    group: str                      # ui | window | tasks | notify | paths | files
    options: tuple[str, ...] | None = None
    min: float | None = None
    max: float | None = None
    help: str | None = None         # ключ в help.*.json
    advanced: bool = False
    hidden: bool = False            # внутренняя настройка: у неё свой экран, в общем списке «Настроек» её нет
    validator: Callable[[Any], Any] | None = field(default=None, compare=False, repr=False)   # для type == json

    def to_dict(self) -> dict:
        return {"key": self.key, "type": self.type, "default": self.default, "group": self.group,
                "options": list(self.options) if self.options else None,
                "min": self.min, "max": self.max, "help": self.help, "advanced": self.advanced,
                "hidden": self.hidden}


def _kind_overrides(v: Any) -> dict[str, str]:
    if not isinstance(v, dict) or any(k_ not in ("llm", "embedding") for k_ in v.values()):
        raise ValueError("ожидался объект {имя_модели: llm|embedding}")
    return {str(k): val for k, val in v.items()}


def _str_list(v: Any, limit: int) -> list[str]:
    if not isinstance(v, list) or any(not isinstance(x, str) for x in v) or len(v) > limit:
        raise ValueError("ожидался список строк")
    return list(v)


DEFINITIONS: tuple[SettingDef, ...] = (
    SettingDef("ui.language", "enum", "ru", "ui", options=("ru", "en")),
    SettingDef("ui.theme", "enum", "system", "ui", options=("system", "light", "dark")),
    SettingDef("ui.animations", "bool", True, "ui"),
    SettingDef("ui.font_size", "enum", "m", "ui", options=("s", "m", "l")),
    SettingDef("ui.task_detail", "enum", "animated", "ui", options=("minimal", "animated", "detailed")),
    SettingDef("ui.results_view", "enum", "linked", "ui", options=("feed", "table", "linked")),
    SettingDef("ui.sidebar_collapsed", "bool", False, "ui"),
    SettingDef("ui.pdf_dark", "enum", "auto", "ui", options=("auto", "off", "on")),
    SettingDef("ui.hotkeys", "json", dict(HK.DEFAULTS), "ui", hidden=True, validator=HK.validate),
    SettingDef("app.close_action", "enum", "ask", "window", options=("ask", "quit", "background")),
    SettingDef("app.tray", "bool", True, "window"),
    SettingDef("tasks.eta_window", "int", 10, "tasks", min=3, max=100, help="eta_window"),
    SettingDef("notify.system", "bool", False, "notify"),
    SettingDef("notify.sound", "bool", False, "notify"),
    SettingDef("recents.enabled", "bool", True, "files"),
    SettingDef("ollama.url", "str", "http://127.0.0.1:11434", "paths"),
    SettingDef("ollama.exe", "str", "", "paths"),
    SettingDef("ollama.timeout_s", "int", 1800, "paths", min=10, max=86400),
    SettingDef("ollama.stop_on_exit", "bool", True, "paths"),
    SettingDef("ollama.server_env", "json", {}, "models", validator=P.validate_server_env, hidden=True),
    SettingDef("models.llm", "str", "", "models", hidden=True),
    SettingDef("models.llm_final", "str", "", "models", hidden=True),
    SettingDef("models.embed", "str", "", "models", hidden=True),
    SettingDef("models.kind_overrides", "json", {}, "models", validator=lambda v: _kind_overrides(v), hidden=True),
    SettingDef("model.params", "json", dict(P.DEFAULTS), "models", validator=P.validate_params, hidden=True),
    SettingDef("ui.show_advanced", "bool", False, "ui", hidden=True),
    SettingDef("gpu.manual_vram_gb", "float", 0.0, "models", min=0, max=512, hidden=True),
    SettingDef("gpu.index", "int", 0, "models", min=0, max=16, hidden=True),
    SettingDef("vram.overhead_gb", "float", 0.5, "models", min=0, max=8, hidden=True),
    SettingDef("vram.kv_cache_type", "enum", "f16", "models", options=("f16", "q8_0", "q4_0"), hidden=True),
    SettingDef("vram.parallel", "int", 1, "models", min=1, max=64, hidden=True),
    SettingDef("export.dir", "str", "", "paths"),
    SettingDef("profiles.suggest_dismissed", "bool", False, "ui", hidden=True),
    SettingDef("docling.python", "str", "", "paths"),
    SettingDef("docling.artifacts_path", "str", "", "paths"),
    SettingDef("docling.output_dir", "str", "", "paths"),
    SettingDef("docling.offline", "bool", True, "paths"),
    SettingDef("docling.auto_index", "bool", False, "tasks"),
    SettingDef("docling.keep_warm_min", "int", 2, "paths", min=0, max=240),
    SettingDef("quality.min_chars", "int", 30, "tasks", min=0, max=1000),
    SettingDef("quality.median_ratio", "float", 0.2, "tasks", min=0.0, max=1.0),
    SettingDef("docling.worker", "str", "", "paths", hidden=True),
    SettingDef("docling.options", "json", dict(DO.DEFAULTS), "models", hidden=True, validator=DO.validate_options),
    SettingDef("scan.options", "json", dict(SO.DEFAULTS), "models", hidden=True, validator=SO.validate),
    SettingDef("rag.options", "json", dict(RO.DEFAULTS), "models", hidden=True, validator=RO.validate),
    SettingDef("compare.options", "json", dict(CMP.DEFAULTS), "models", hidden=True, validator=CMP.validate),
    SettingDef("models.llm_b", "str", "", "models", hidden=True),
    SettingDef("search.targets", "json", [], "files", hidden=True, validator=lambda v: _str_list(v, 20000)),
    SettingDef("search.mode", "enum", "scan", "files", options=("scan", "rag", "hybrid", "words"), hidden=True),
)
BY_KEY = {d.key: d for d in DEFINITIONS}


def coerce(defn: SettingDef, value: Any) -> Any:
    """Проверить и привести значение к типу определения; иначе SettingError."""
    key = defn.key
    if defn.type == "bool":
        if isinstance(value, bool):
            return value
        raise SettingError("bad_type", key, "ожидалось true/false")
    if defn.type in ("int", "float"):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise SettingError("bad_type", key, "ожидалось число")
        v: Any = int(value) if defn.type == "int" else float(value)
        if defn.type == "int" and float(value) != v:
            raise SettingError("bad_type", key, "ожидалось целое число")
        if defn.min is not None and v < defn.min:
            raise SettingError("out_of_range", key, f"минимум {defn.min}")
        if defn.max is not None and v > defn.max:
            raise SettingError("out_of_range", key, f"максимум {defn.max}")
        return v
    if defn.type == "enum":
        if value in (defn.options or ()):
            return value
        raise SettingError("bad_option", key, f"допустимо: {', '.join(defn.options or ())}")
    if defn.type == "str":
        if isinstance(value, str):
            return value.strip()
        raise SettingError("bad_type", key, "ожидалась строка")
    if defn.type == "json":
        try:
            return defn.validator(value) if defn.validator else value
        except ValueError as exc:       # ParamError и подобные
            raise SettingError(getattr(exc, "code", "bad_value"), key, str(exc)) from exc
    raise SettingError("bad_type", key, "неизвестный тип")


class SettingsStore:
    """Значения в БД + необязательные переопределения в памяти (демо-режим)."""

    def __init__(self, db: Database, bus: EventBus | None = None, overrides: dict[str, Any] | None = None):
        self._db = db
        self._bus = bus
        self.overrides: dict[str, Any] = dict(overrides or {})

    def get(self, key: str) -> Any:
        defn = BY_KEY.get(key)
        if defn is None:
            raise KeyError(key)
        if key in self.overrides:
            return self.overrides[key]
        row = self._db.query_one("SELECT value_json FROM settings WHERE key=?", (key,))
        if row is None:
            return defn.default
        try:
            return coerce(defn, loads(row["value_json"]))
        except SettingError:
            return defn.default  # повреждённое значение не должно ронять приложение

    def all(self) -> dict[str, Any]:
        stored = {r["key"]: r["value_json"] for r in self._db.query("SELECT key, value_json FROM settings")}
        out: dict[str, Any] = {}
        for d in DEFINITIONS:
            if d.key in self.overrides:
                out[d.key] = self.overrides[d.key]
            elif d.key in stored:
                try:
                    out[d.key] = coerce(d, loads(stored[d.key]))
                except SettingError:
                    out[d.key] = d.default
            else:
                out[d.key] = d.default
        return out

    def set_many(self, values: dict[str, Any]) -> dict[str, Any]:
        clean: dict[str, Any] = {}
        for key, value in values.items():
            defn = BY_KEY.get(key)
            if defn is None:
                raise SettingError("unknown_key", key, "неизвестная настройка")
            clean[key] = coerce(defn, value)
        with self._db.transaction() as conn:
            for key, value in clean.items():
                conn.execute(
                    "INSERT INTO settings(key, value_json) VALUES(?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json",
                    (key, dumps(value)),
                )
        if self._bus is not None:
            self._bus.publish("settings.changed", {"values": clean})
        return clean

    def reset(self, key: str) -> None:
        self._db.execute("DELETE FROM settings WHERE key=?", (key,))
        if self._bus is not None:
            self._bus.publish("settings.changed", {"values": {key: BY_KEY[key].default}})

    @staticmethod
    def schema() -> list[dict]:
        return [d.to_dict() for d in DEFINITIONS]
