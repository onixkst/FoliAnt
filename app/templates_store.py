"""Шаблоны вопросов (п. 8.8 ТЗ): вопрос + настройки запуска + свои промпты; несколько встроенных примеров."""
from __future__ import annotations

import time
from typing import Any

from .core.db import Database, dumps, loads

# builtin_key → (название RU, вопрос RU, настройки запуска). Тексты EN подставляет интерфейс по ключам `tpl.<key>.*`.
BUILTIN: dict[str, tuple[str, str, dict[str, Any]]] = {
    "params": ("Параметры и значения", "Какие параметры задаются, какие у них допустимые значения и значения по умолчанию?", {"mode": "scan"}),
    "limits": ("Ограничения и предупреждения", "Какие ограничения применения, предупреждения и условия безопасной эксплуатации описаны?", {"mode": "scan"}),
    "specs": ("Технические характеристики", "Перечисли технические характеристики: напряжение питания, ток, частоты, габариты, диапазон температур.", {"mode": "hybrid"}),
    "errors": ("Коды ошибок", "Какие коды ошибок описаны и что означает каждый из них?", {"mode": "scan"}),
    "steps": ("Порядок действий", "Опиши пошагово порядок настройки и ввода в эксплуатацию.", {"mode": "rag"}),
    "exact": ("Точные слова: регистры и коды", "REG_0x1F «код ошибки»", {"mode": "words"}),
}


def _row(r: dict[str, Any]) -> dict[str, Any]:
    r = dict(r)
    r["prompts"] = loads(r.pop("prompts_json"), {})
    r["settings"] = loads(r.pop("settings_json"), {})
    r["builtin"] = r["builtin_key"] is not None
    return r


class TemplateStore:
    def __init__(self, db: Database):
        self.db = db

    def seed(self) -> None:
        for key, (name, question, settings) in BUILTIN.items():
            if not self.db.query_one("SELECT 1 AS x FROM templates WHERE builtin_key=?", (key,)):
                self.db.execute("INSERT INTO templates(name, question, settings_json, builtin_key, created) VALUES(?,?,?,?,?)",
                                (name, question, dumps(settings), key, time.time()))

    def list(self, q: str | None = None) -> list[dict[str, Any]]:
        sql, args = "SELECT * FROM templates", ()
        if q:
            sql += " WHERE name LIKE ? OR question LIKE ?"
            args = (f"%{q}%", f"%{q}%")
        sql += " ORDER BY builtin_key IS NOT NULL, last_used DESC, name"
        return [_row(r) for r in self.db.query(sql, args)]

    def get(self, tid: int) -> dict[str, Any] | None:
        r = self.db.query_one("SELECT * FROM templates WHERE id=?", (tid,))
        return _row(r) if r else None

    def create(self, name: str, question: str, settings: dict[str, Any], prompts: dict[str, str]) -> dict[str, Any]:
        cur = self.db.execute("INSERT INTO templates(name, question, prompts_json, settings_json, created) VALUES(?,?,?,?,?)",
                              (name, question, dumps(prompts), dumps(settings), time.time()))
        return self.get(int(cur.lastrowid))  # type: ignore[return-value]

    def update(self, tid: int, name: str, question: str, settings: dict[str, Any], prompts: dict[str, str]) -> dict[str, Any] | None:
        self.db.execute("UPDATE templates SET name=?, question=?, prompts_json=?, settings_json=? WHERE id=?",
                        (name, question, dumps(prompts), dumps(settings), tid))
        return self.get(tid)

    def delete(self, tid: int) -> bool:
        t = self.get(tid)
        if not t or t["builtin"]:
            return False                              # встроенные примеры не удаляются (их можно сохранить копией)
        self.db.execute("DELETE FROM templates WHERE id=?", (tid,))
        return True

    def touch(self, tid: int) -> None:
        self.db.execute("UPDATE templates SET last_used=?, uses=uses+1 WHERE id=?", (time.time(), tid))
