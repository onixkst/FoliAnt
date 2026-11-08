"""Профили настроек: сохранить / загрузить / дублировать / удалить, экспорт и импорт `.json`, метка ПК."""
from __future__ import annotations

import json
import platform
import re
import time
from pathlib import Path
from typing import Any

from . import APP_SLUG, __version__
from .core.db import Database, dumps, loads
from .core.settings import BY_KEY, SettingError, SettingsStore, coerce

FORMAT = f"{APP_SLUG}-profile"
VERSION = 1
# Пути и прочее, что привязано к конкретному ПК: исключается чекбоксом «Не переносить пути»
PATH_KEYS = frozenset({"ollama.exe", "docling.python", "docling.artifacts_path", "docling.output_dir", "docling.worker",
                       "search.targets", "export.dir"})
# Не входит в профиль никогда: состояние окружения, а не предпочтения
SKIP_KEYS = frozenset({"gpu.manual_vram_gb", "gpu.index"})


def default_label() -> str:
    return platform.node() or "PC"


def collect(settings: SettingsStore, *, include_paths: bool = True) -> dict[str, Any]:
    vals = settings.all()
    return {k: v for k, v in vals.items() if k not in SKIP_KEYS and (include_paths or k not in PATH_KEYS) and k not in settings.overrides}


def validate_settings(values: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, str]]]:
    """Оставить из профиля только известные и корректные значения; остальное вернуть как список пропущенных с причиной."""
    ok: dict[str, Any] = {}
    skipped: list[dict[str, str]] = []
    for k, v in (values or {}).items():
        d = BY_KEY.get(k)
        if d is None:
            skipped.append({"key": k, "reason": "unknown_key"})
            continue
        try:
            ok[k] = coerce(d, v)
        except SettingError as exc:
            skipped.append({"key": k, "reason": exc.code})
    return ok, skipped


def safe_name(name: str) -> str:
    return re.sub(r"[^\w.\- ]+", "_", name, flags=re.UNICODE).strip(" ._") or "profile"


class ProfileStore:
    def __init__(self, db: Database, settings: SettingsStore):
        self.db, self.settings = db, settings

    @staticmethod
    def _row(r: dict[str, Any], full: bool = False) -> dict[str, Any]:
        body = loads(r["json"], {})
        out = {"id": r["id"], "name": r["name"], "hardware_label": r["hardware_label"], "created": r["created"],
               "keys": len(body.get("settings", {})), "includes_paths": body.get("includes_paths", True),
               "gpu": body.get("gpu"), "app_version": body.get("app_version")}
        if full:
            out["settings"] = body.get("settings", {})
        return out

    def list(self) -> list[dict[str, Any]]:
        return [self._row(r) for r in self.db.query("SELECT * FROM profiles ORDER BY name")]

    def get(self, pid: int, full: bool = False) -> dict[str, Any] | None:
        r = self.db.query_one("SELECT * FROM profiles WHERE id=?", (pid,))
        return self._row(r, full) if r else None

    def _unique(self, name: str) -> str:
        base, n = name, 2
        while self.db.query_one("SELECT 1 AS x FROM profiles WHERE name=?", (name,)):
            name, n = f"{base} ({n})", n + 1
        return name

    def save(self, name: str, *, label: str | None = None, gpu: str | None = None, include_paths: bool = True,
             overwrite_id: int | None = None) -> dict[str, Any]:
        body = {"format": FORMAT, "version": VERSION, "app_version": __version__, "includes_paths": include_paths, "gpu": gpu,
                "settings": collect(self.settings, include_paths=include_paths)}
        if overwrite_id is not None:
            self.db.execute("UPDATE profiles SET json=?, hardware_label=COALESCE(?, hardware_label) WHERE id=?",
                            (dumps(body), label, overwrite_id))
            return self.get(overwrite_id)  # type: ignore[return-value]
        cur = self.db.execute("INSERT INTO profiles(name, hardware_label, json, created) VALUES(?,?,?,?)",
                              (self._unique(name), label or default_label(), dumps(body), time.time()))
        return self.get(int(cur.lastrowid))  # type: ignore[return-value]

    def duplicate(self, pid: int) -> dict[str, Any] | None:
        r = self.db.query_one("SELECT * FROM profiles WHERE id=?", (pid,))
        if not r:
            return None
        cur = self.db.execute("INSERT INTO profiles(name, hardware_label, json, created) VALUES(?,?,?,?)",
                              (self._unique(f"{r['name']} (копия)"), r["hardware_label"], r["json"], time.time()))
        return self.get(int(cur.lastrowid))

    def rename(self, pid: int, name: str, label: str | None) -> dict[str, Any] | None:
        clash = self.db.query_one("SELECT id FROM profiles WHERE name=? AND id!=?", (name, pid))
        if clash:
            raise ValueError("name_taken")
        self.db.execute("UPDATE profiles SET name=?, hardware_label=? WHERE id=?", (name, label, pid))
        return self.get(pid)

    def delete(self, pid: int) -> bool:
        return self.db.execute("DELETE FROM profiles WHERE id=?", (pid,)).rowcount > 0

    def apply(self, pid: int, *, include_paths: bool = True) -> dict[str, Any]:
        p = self.get(pid, full=True)
        if p is None:
            raise KeyError(pid)
        values, skipped = validate_settings(p["settings"])
        if not include_paths:
            values = {k: v for k, v in values.items() if k not in PATH_KEYS}
        values = {k: v for k, v in values.items() if k not in self.settings.overrides}
        applied = self.settings.set_many(values)
        return {"applied": len(applied), "skipped": skipped, "name": p["name"]}

    # --- файлы ---------------------------------------------------------------------------------
    def export(self, pid: int, path: Path, *, include_paths: bool = True) -> Path:
        p = self.get(pid, full=True)
        if p is None:
            raise KeyError(pid)
        settings = p["settings"] if include_paths else {k: v for k, v in p["settings"].items() if k not in PATH_KEYS}
        body = {"format": FORMAT, "version": VERSION, "name": p["name"], "hardware_label": p["hardware_label"], "created": p["created"],
                "app_version": p["app_version"], "gpu": p["gpu"], "includes_paths": include_paths and p["includes_paths"], "settings": settings}
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(body, ensure_ascii=False, indent=2), encoding="utf-8")
        return path

    def import_file(self, path: Path) -> dict[str, Any]:
        try:
            body = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as exc:
            raise ValueError(f"unreadable:{exc}") from exc
        if not isinstance(body, dict) or body.get("format") != FORMAT or not isinstance(body.get("settings"), dict):
            raise ValueError("not_a_profile")
        values, skipped = validate_settings(body["settings"])
        clean = {"format": FORMAT, "version": VERSION, "app_version": body.get("app_version"), "includes_paths": bool(body.get("includes_paths", True)),
                 "gpu": body.get("gpu"), "settings": values}
        name = str(body.get("name") or path.stem)[:80]
        cur = self.db.execute("INSERT INTO profiles(name, hardware_label, json, created) VALUES(?,?,?,?)",
                              (self._unique(name), str(body.get("hardware_label") or "")[:80] or None, dumps(clean), time.time()))
        prof = self.get(int(cur.lastrowid))
        return {"profile": prof, "skipped": skipped, "foreign_version": body.get("app_version") not in (None, __version__)}
