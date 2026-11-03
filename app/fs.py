"""Серверный файловый браузер (п. 7 ТЗ): листинг папок, диски, быстрые места."""
from __future__ import annotations

import os
import re
import time
from pathlib import Path, PurePath, PurePosixPath, PureWindowsPath
from typing import Any

from . import platform_win
from .config import FS_LIST_LIMIT

_DRIVE_ONLY = re.compile(r"^[A-Za-z]:$")


class FsError(Exception):
    def __init__(self, code: str, status: int, message: str = ""):
        super().__init__(message or code)
        self.code = code
        self.status = status


def normalize(path: str, *, windows: bool | None = None) -> str:
    """Привести ввод пользователя к абсолютному пути (`D:` → `D:\\`, `~` → домашняя папка)."""
    win = platform_win.is_windows() if windows is None else windows
    p = (path or "").strip().strip('"')
    if not p:
        raise FsError("fs_empty_path", 400)
    if p.startswith("~"):
        p = str(Path.home()) + p[1:]
    if win and _DRIVE_ONLY.match(p):
        p += "\\"
    return p


def breadcrumbs(path: str, *, windows: bool | None = None) -> list[dict[str, str]]:
    """Цепочка «хлебных крошек» от корня до папки (чистая функция — тестируется на PureWindowsPath)."""
    win = platform_win.is_windows() if windows is None else windows
    pure: PurePath = PureWindowsPath(path) if win else PurePosixPath(path)
    parts = pure.parts
    out: list[dict[str, str]] = []
    for i, part in enumerate(parts):
        out.append({"name": part.rstrip("\\/") or part, "path": str(type(pure)(*parts[: i + 1]))})
    return out


def parent_of(path: str, *, windows: bool | None = None) -> str | None:
    """Родитель папки; для корня диска/`/` — None (в интерфейсе это «список дисков»)."""
    win = platform_win.is_windows() if windows is None else windows
    pure: PurePath = PureWindowsPath(path) if win else PurePosixPath(path)
    parent = pure.parent
    return None if parent == pure else str(parent)


def _ext(name: str) -> str:
    return os.path.splitext(name)[1].lower().lstrip(".")


def list_dir(path: str, *, exts: set[str] | None = None, dirs_only: bool = False,
             show_hidden: bool = False, limit: int = FS_LIST_LIMIT) -> dict[str, Any]:
    p = normalize(path)
    if not os.path.exists(p):
        raise FsError("fs_not_found", 404, p)
    if not os.path.isdir(p):
        raise FsError("fs_not_dir", 400, p)
    entries: list[dict[str, Any]] = []
    truncated = False
    try:
        with os.scandir(p) as it:
            for de in it:
                try:
                    st = de.stat()
                except OSError:
                    st = None
                if not show_hidden and platform_win.is_hidden(de.name, st):
                    continue
                try:
                    is_dir = de.is_dir()
                except OSError:
                    is_dir = False
                if is_dir:
                    entries.append({"name": de.name, "path": str(Path(p) / de.name), "is_dir": True,
                                    "size": None, "mtime": st.st_mtime if st else None, "ext": ""})
                elif not dirs_only:
                    ext = _ext(de.name)
                    if exts and ext not in exts:
                        continue
                    entries.append({"name": de.name, "path": str(Path(p) / de.name), "is_dir": False,
                                    "size": st.st_size if st else None, "mtime": st.st_mtime if st else None,
                                    "ext": ext})
                if len(entries) >= limit:
                    truncated = True
                    break
    except PermissionError as exc:
        raise FsError("fs_denied", 403, p) from exc
    entries.sort(key=lambda e: (not e["is_dir"], e["name"].casefold()))
    return {"path": p, "parent": parent_of(p), "breadcrumbs": breadcrumbs(p), "entries": entries,
            "truncated": truncated}


def stat_path(path: str) -> dict[str, Any]:
    p = normalize(path)
    if not os.path.exists(p):
        return {"path": p, "exists": False}
    st = os.stat(p)
    return {"path": p, "exists": True, "is_dir": os.path.isdir(p), "size": st.st_size if os.path.isfile(p) else None,
            "mtime": st.st_mtime, "ext": _ext(p)}


def roots(recent: list[dict[str, Any]]) -> dict[str, Any]:
    drives = platform_win.list_drives()
    places = [{"key": k, "path": str(v)} for k, v in platform_win.common_places()]
    return {"drives": [{"path": d} for d in drives], "places": places, "recent": recent,
            "windows": platform_win.is_windows(), "sep": os.sep}


# --- Последние пути --------------------------------------------------------
def add_recent(db, paths: list[str], kind: str, keep: int) -> None:
    now = time.time()
    with db.transaction() as conn:
        for p in paths:
            conn.execute("INSERT INTO recent_paths(path, kind, used) VALUES(?,?,?) "
                         "ON CONFLICT(path) DO UPDATE SET used=excluded.used, kind=excluded.kind", (p, kind, now))
        conn.execute("DELETE FROM recent_paths WHERE path NOT IN "
                     "(SELECT path FROM recent_paths ORDER BY used DESC LIMIT ?)", (keep,))


def get_recent(db, limit: int) -> list[dict[str, Any]]:
    return db.query("SELECT path, kind, used FROM recent_paths ORDER BY used DESC LIMIT ?", (limit,))


def clear_recent(db) -> None:
    db.execute("DELETE FROM recent_paths")
