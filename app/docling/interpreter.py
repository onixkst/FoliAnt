"""Поиск интерпретатора Python с Docling (п. 6.1 ТЗ: «по умолчанию автопоиск»)."""
from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

from .. import platform_win

PROBE_CODE = "import importlib.util as u,sys;print(int(u.find_spec('docling') is not None))"


def has_docling(python: str, *, runner: Callable[..., subprocess.CompletedProcess] = subprocess.run,
                timeout: float = 20.0) -> bool:
    """Быстрая проверка без импорта: есть ли пакет `docling` у данного интерпретатора."""
    try:
        r = runner([python, "-c", PROBE_CODE], capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL,
                   **({"creationflags": platform_win.CREATE_NO_WINDOW} if platform_win.is_windows() else {}))
    except (OSError, subprocess.TimeoutExpired):
        return False
    return r.returncode == 0 and r.stdout.strip() == "1"


def candidates(env: dict[str, str] | None = None, home: Path | None = None) -> list[str]:
    """Типичные места: переменная DOCLING_PYTHON, тот же интерпретатор, venv в домашней папке, PATH."""
    e = os.environ if env is None else env
    home = home or Path.home()
    out: list[str] = []
    if e.get("DOCLING_PYTHON"):
        out.append(e["DOCLING_PYTHON"])
    out.append(sys.executable)
    sub = "Scripts/python.exe" if platform_win.is_windows() else "bin/python"
    for name in ("docling", "docling-env", "docling_env", ".docling", "venv-docling", "venvs/docling", ".venv-docling"):
        out.append(str(home / name / sub))
    import shutil
    for exe in ("python", "python3"):
        w = shutil.which(exe)
        if w:
            out.append(w)
    seen: set[str] = set()
    return [c for c in out if not (c in seen or seen.add(c))]


def find_python(configured: str = "", *, exists: Callable[[str], bool] = os.path.exists,
                probe: Callable[[str], bool] = has_docling, env: dict[str, str] | None = None,
                home: Path | None = None) -> tuple[str | None, str]:
    """(путь | None, источник): setting | auto | missing | configured_missing.

    Заданный в настройках путь не подменяется «умным» поиском: если он неверен, это явная ошибка.
    """
    if configured.strip():
        p = configured.strip()
        return (p, "setting") if exists(p) else (None, "configured_missing")
    for c in candidates(env, home):
        if exists(c) and probe(c):
            return c, "auto"
    return None, "missing"
