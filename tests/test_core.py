"""БД и миграции, настройки, i18n-помощники."""
from __future__ import annotations

import pytest

from app.core import i18n
from app.core.db import Database
from app.core.events import EventBus
from app.core.migrations import MIGRATIONS
from app.core.settings import BY_KEY, DEFINITIONS, SettingError, SettingsStore


def test_migrations_applied_and_idempotent(tmp_path):
    p = tmp_path / "a.db"
    db = Database(p)
    assert db.schema_version == len(MIGRATIONS)
    tables = {r["name"] for r in db.query("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"settings", "tasks", "task_log", "task_checkpoints", "task_steps", "recent_paths", "profiles"} <= tables
    db.close()
    db2 = Database(p)                                    # повторное открытие не ломает схему
    assert db2.schema_version == len(MIGRATIONS)


def test_new_migration_is_applied_to_existing_db(tmp_path):
    p = tmp_path / "b.db"
    Database(p, migrations=MIGRATIONS).close()
    db = Database(p, migrations=MIGRATIONS + ["CREATE TABLE extra(x INTEGER);"])
    assert db.schema_version == len(MIGRATIONS) + 1
    db.execute("INSERT INTO extra VALUES (1)")


def test_wal_mode_and_fts5(tmp_path):
    db = Database(tmp_path / "c.db")
    assert db.query_one("PRAGMA journal_mode")["journal_mode"] == "wal"
    assert db.has_fts5()


def test_transaction_rolls_back(tmp_path):
    db = Database(tmp_path / "d.db")
    with pytest.raises(RuntimeError):
        with db.transaction() as c:
            c.execute("INSERT INTO settings VALUES('x','1')")
            raise RuntimeError
    assert db.query("SELECT * FROM settings") == []


@pytest.fixture
def store(tmp_path):
    return SettingsStore(Database(tmp_path / "s.db"), EventBus())


def test_defaults_and_roundtrip(store):
    assert store.get("ui.language") == "ru" and store.get("tasks.eta_window") == 10
    store.set_many({"ui.theme": "dark", "tasks.eta_window": 25, "ui.animations": False})
    assert store.get("ui.theme") == "dark" and store.get("tasks.eta_window") == 25
    assert store.all()["ui.animations"] is False


@pytest.mark.parametrize("key,value,code", [
    ("ui.theme", "pink", "bad_option"), ("tasks.eta_window", 1, "out_of_range"), ("tasks.eta_window", 500, "out_of_range"),
    ("tasks.eta_window", "10", "bad_type"), ("tasks.eta_window", 10.5, "bad_type"), ("ui.animations", 1, "bad_type"),
    ("no.such", 1, "unknown_key"),
])
def test_validation(store, key, value, code):
    with pytest.raises(SettingError) as e:
        store.set_many({key: value})
    assert e.value.code == code


def test_invalid_batch_is_atomic(store):
    with pytest.raises(SettingError):
        store.set_many({"ui.theme": "dark", "ui.font_size": "xxl"})
    assert store.get("ui.theme") == "system"


def test_corrupt_stored_value_falls_back_to_default(store):
    store._db.execute("INSERT INTO settings VALUES('ui.theme', '\"neon\"')")
    assert store.get("ui.theme") == "system"


def test_override_wins_and_is_not_persisted(tmp_path):
    db = Database(tmp_path / "o.db")
    s = SettingsStore(db, overrides={"ollama.url": "http://127.0.0.1:1"})
    assert s.get("ollama.url") == "http://127.0.0.1:1"
    assert db.query("SELECT * FROM settings") == []


def test_every_definition_has_valid_default():
    from app.core.settings import coerce
    for d in DEFINITIONS:
        assert coerce(d, d.default) == d.default
    assert len(BY_KEY) == len(DEFINITIONS)


def test_settings_publish_event(tmp_path):
    import asyncio

    async def run():
        bus = EventBus()
        bus.bind_loop(asyncio.get_running_loop())
        sub = bus.subscribe()
        SettingsStore(Database(tmp_path / "e.db"), bus).set_many({"ui.theme": "light"})
        return await asyncio.wait_for(sub.queue.get(), 1)

    ev = asyncio.run(run())
    assert ev["type"] == "settings.changed" and ev["data"]["values"] == {"ui.theme": "light"}


def test_plural_helpers():
    assert i18n.plural_base("unit.files.few") == "unit.files"
    assert i18n.plural_base("a.b.other") == "a.b" and i18n.plural_base("a.b") == "a.b"
    assert i18n.normalize_keys({"x.one", "x.other", "y"}) == {"x", "y"}
