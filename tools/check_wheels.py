#!/usr/bin/env python3
"""Проверка: у всех зависимостей программы есть готовые колёса под Windows (компилировать на ПК не придётся).

  python tools/check_wheels.py                      # версия Python из файла PYTHON_VERSION
  python tools/check_wheels.py --python 3.12 3.13

Запускается где угодно с доступом к PyPI. Ничего не устанавливает: `pip download` во временную папку.
Маркеры окружения (`sys_platform == "win32"`) pip вычисляет по ТЕКУЩЕЙ ОС, поэтому Windows-зависимости
перечислены отдельно (WIN_EXTRAS) и скачиваются с --no-deps.
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from app.config import target_python_version  # noqa: E402
# Зависимости, которые pip на не-Windows сам не подтянет (цепочка pywebview + colorama для click)
WIN_ONLY = ("pywebview", "pystray", "pillow")      # зависят от платформы: скачиваются отдельно, с --no-deps
WIN_EXTRAS = ["pywebview", "pythonnet", "clr_loader", "cffi", "pycparser", "bottle", "typing_extensions", "colorama", "pystray", "six", "pillow"]
# Чисто питоновские пакеты без колеса: собираются в колесо на машине сборки (`pip wheel`), компилятор не нужен
PURE_SDIST_OK = ["proxy_tools"]


def read_requirements(path: Path) -> list[str]:
    """Требования без комментариев и маркеров окружения; платформенные пакеты (WIN_ONLY) уходят в WIN_EXTRAS."""
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip()
        if not line or line.startswith("-"):
            continue
        spec = line.split(";", 1)[0].strip()
        if re.match(rf"({'|'.join(WIN_ONLY)})\b", spec, re.I):
            continue
        out.append(spec)
    return out


def pip_download_cmd(py_version: str, dest: Path, packages: list[str], *, no_deps: bool, binary_only: bool = True) -> list[str]:
    tag = "cp" + py_version.replace(".", "")
    cmd = [sys.executable, "-m", "pip", "download", "--platform", "win_amd64", "--python-version", py_version,
           "--implementation", "cp", "--abi", tag, "-d", str(dest), "-q", "--disable-pip-version-check"]
    if binary_only:
        cmd += ["--only-binary=:all:"]
    if no_deps:
        cmd += ["--no-deps"]
    return cmd + packages


def check(py_versions: list[str], requirements: Path, run: Callable[..., subprocess.CompletedProcess] = subprocess.run) -> list[dict]:
    reqs = read_requirements(requirements)
    rows: list[dict] = []
    for ver in py_versions:
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp)
            r = run(pip_download_cmd(ver, dest, reqs, no_deps=False), capture_output=True, text=True)
            rows.append({"python": ver, "group": "зависимости программы (с транзитивными)", "ok": r.returncode == 0,
                         "files": len(list(dest.glob("*.whl"))), "detail": (r.stderr or "").strip()[-300:]})
            for pkg in WIN_EXTRAS:
                r = run(pip_download_cmd(ver, dest, [pkg], no_deps=True), capture_output=True, text=True)
                rows.append({"python": ver, "group": f"Windows: {pkg}", "ok": r.returncode == 0, "files": None,
                             "detail": (r.stderr or "").strip()[-200:]})
            for pkg in PURE_SDIST_OK:
                r = run(pip_download_cmd(ver, dest, [pkg], no_deps=True), capture_output=True, text=True)
                if r.returncode == 0:
                    rows.append({"python": ver, "group": f"Windows: {pkg}", "ok": True, "files": None, "detail": "есть колесо"})
                    continue
                r2 = run([sys.executable, "-m", "pip", "download", "--no-binary=:all:", "--no-deps",
                          "-d", str(dest), "-q", "--disable-pip-version-check", pkg], capture_output=True, text=True)
                has_sdist = bool(list(dest.glob(f"{pkg}*.tar.gz")) or list(dest.glob(f"{pkg}*.zip")))
                rows.append({"python": ver, "group": f"Windows: {pkg}", "ok": has_sdist, "files": None,
                             "detail": "колеса нет, есть sdist: build_portable.py соберёт колесо (чистый Python)" if has_sdist
                             else (r2.stderr or "").strip()[-200:]})
    return rows


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    default_python = ".".join(target_python_version().split(".")[:2])
    ap.add_argument("--python", nargs="+", default=[default_python], help=f"целевые версии Python (по умолчанию {default_python} из PYTHON_VERSION)")
    ap.add_argument("--requirements", type=Path, default=ROOT / "requirements.txt")
    a = ap.parse_args(argv)
    rows = check(a.python, a.requirements)
    for r in rows:
        mark = "OK  " if r["ok"] else "FAIL"
        extra = f" ({r['files']} колёс)" if r["files"] else ""
        print(f"[{mark}] py{r['python']}  {r['group']}{extra}" + ("" if r["ok"] else f"\n       {r['detail']}"))
        if r["ok"] and "sdist" in r["detail"]:
            print(f"       {r['detail']}")
    bad = [r for r in rows if not r["ok"]]
    print("\nИтог: " + ("все зависимости доступны для Windows" if not bad else f"проблем: {len(bad)}"))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
