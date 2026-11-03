"""Тонкая обёртка над sqlite3: один процесс-владелец, WAL, миграции."""
from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from .migrations import MIGRATIONS


class Database:
    def __init__(self, path: Path | str, migrations: list[str] | None = None):
        self.path = str(path)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys=ON")
        self._conn.execute("PRAGMA busy_timeout=5000")
        if self.path != ":memory:":
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA synchronous=NORMAL")
        self._migrations = MIGRATIONS if migrations is None else migrations
        self.migrate()

    # --- миграции ---------------------------------------------------------
    @property
    def schema_version(self) -> int:
        return int(self._conn.execute("PRAGMA user_version").fetchone()[0])

    def migrate(self) -> None:
        with self._lock:
            current = self.schema_version
            for i in range(current, len(self._migrations)):
                self._conn.execute("BEGIN IMMEDIATE")
                try:
                    for stmt in _split_script(self._migrations[i]):
                        self._conn.execute(stmt)
                    self._conn.execute(f"PRAGMA user_version={i + 1}")
                    self._conn.execute("COMMIT")
                except Exception:
                    self._conn.execute("ROLLBACK")
                    raise

    # --- запросы ----------------------------------------------------------
    def execute(self, sql: str, params: tuple | dict = ()) -> sqlite3.Cursor:
        with self._lock:
            return self._conn.execute(sql, params)

    def query(self, sql: str, params: tuple | dict = ()) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(r) for r in self._conn.execute(sql, params).fetchall()]

    def query_one(self, sql: str, params: tuple | dict = ()) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(sql, params).fetchone()
            return dict(row) if row is not None else None

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                yield self._conn
                self._conn.execute("COMMIT")
            except Exception:
                self._conn.execute("ROLLBACK")
                raise

    def close(self) -> None:
        with self._lock:
            try:
                self._conn.close()
            except sqlite3.Error:
                pass

    # --- вспомогательное --------------------------------------------------
    def has_fts5(self) -> bool:
        with self._lock:
            try:
                self._conn.execute("CREATE VIRTUAL TABLE temp.__fts_probe USING fts5(x)")
                self._conn.execute("DROP TABLE temp.__fts_probe")
                return True
            except sqlite3.Error:
                return False


def _split_script(script: str) -> list[str]:
    """Разбить скрипт на отдельные операторы (триггеров в схеме нет, `;` безопасен)."""
    return [s.strip() for s in script.split(";") if s.strip()]


def dumps(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def loads(text: str | None, default: Any = None) -> Any:
    if not text:
        return default
    try:
        return json.loads(text)
    except ValueError:
        return default
