"""Настройки: единый реестр определений (тип, значение по умолчанию, диапазон) + хранилище в SQLite.

Определения — единственное место со значениями по умолчанию и допустимыми
диапазонами (п. 5.3 ТЗ). Страница «Настройки» строится по `schema()`.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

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
    type: str                       # enum | bool | int | float | str
    default: Any
    group: str                      # ui | window | tasks | notify | paths | files
    options: tuple[str, ...] | None = None
    min: float | None = None
    max: float | None = None
    help: str | None = None         # ключ в help.*.json
    advanced: bool = False

    def to_dict(self) -> dict:
        return {"key": self.key, "type": self.type, "default": self.default, "group": self.group,
                "options": list(self.options) if self.options else None,
                "min": self.min, "max": self.max, "help": self.help, "advanced": self.advanced}


DEFINITIONS: tuple[SettingDef, ...] = (
    SettingDef("ui.language", "enum", "ru", "ui", options=("ru", "en")),
    SettingDef("ui.theme", "enum", "system", "ui", options=("system", "light", "dark")),
    SettingDef("ui.animations", "bool", True, "ui"),
    SettingDef("ui.font_size", "enum", "m", "ui", options=("s", "m", "l")),
    SettingDef("ui.task_detail", "enum", "animated", "ui", options=("minimal", "animated", "detailed")),
    SettingDef("ui.results_view", "enum", "linked", "ui", options=("feed", "table", "linked")),
    SettingDef("ui.sidebar_collapsed", "bool", False, "ui"),
    SettingDef("app.close_action", "enum", "ask", "window", options=("ask", "quit", "background")),
    SettingDef("tasks.eta_window", "int", 10, "tasks", min=3, max=100, help="eta_window"),
    SettingDef("notify.system", "bool", False, "notify"),
    SettingDef("notify.sound", "bool", False, "notify"),
    SettingDef("recents.enabled", "bool", True, "files"),
    SettingDef("ollama.url", "str", "http://127.0.0.1:11434", "paths"),
    SettingDef("docling.python", "str", "", "paths"),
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
