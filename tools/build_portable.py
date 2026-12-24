#!/usr/bin/env python3
"""Сборка комплекта установки FoliAnt для Windows: программа, установщик Python, колёса зависимостей и скрипт развёртки venv.

  python tools/build_portable.py                       # dist/FoliAnt-setup (Python и колёса качаются из интернета)
  python tools/build_portable.py --zip                 # ещё и dist/FoliAnt-setup.zip
  python tools/build_portable.py --python-version 3.12.9   # другая версия Python (по умолчанию — из файла PYTHON_VERSION)
  python tools/build_portable.py --python-installer python-3.12.10-amd64.exe --wheels-dir wheels   # без интернета (всё уже скачано)
  python tools/build_portable.py --verify dist/FoliAnt-setup       # только проверить готовый комплект

Собирается на ПК с интернетом (подойдёт и Linux: колёса качаются под win_amd64, ничего не запускается) и переносится на офлайн-ПК.
Состав комплекта: `Install.bat` + `install.py` (спрашивают папку, ставят Python при его отсутствии, создают `.venv` и ставят колёса без сети),
`program/` (программа), `python/` (официальный установщик Python), `wheels/` (колёса), `LICENSES/`-тексты внутри `program/`, `manifest.json` (хеши).
Docling и модели Ollama в комплект не входят.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile
from collections.abc import Callable
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(ROOT))
import check_wheels as cw  # noqa: E402
from app import APP_NAME, APP_SLUG  # noqa: E402
from app.config import target_python_version  # noqa: E402

PY_INSTALLER_URL = "https://www.python.org/ftp/python/{v}/python-{v}-amd64.exe"
PACKAGE_NAME = f"{APP_NAME}-setup"
INSTALLER_DIR = Path(__file__).resolve().parent / "installer"
INSTALLER_FILES = ("Install.bat", "install.py")
# Что входит в программу (остальное — тесты, отчёты, данные, окружения — нет)
INCLUDE_DIRS = ("app", "static", "i18n", "workers", "docs/screenshots")
INCLUDE_FILES = ("start.py", "Start.bat", "requirements.txt", "PYTHON_VERSION", "README.md", "License.md", "THIRD_PARTY_LICENSES.txt")
INCLUDE_TOOLS = ("verify_env.py", "docling_probe.py")
SKIP_PARTS = {"__pycache__", ".pytest_cache", ".venv", "node_modules"}
SKIP_SUFFIXES = {".pyc", ".pyo", ".db", ".db-wal", ".db-shm"}
REQUIRED_PACKAGES = ("fastapi", "uvicorn", "httpx", "numpy", "psutil", "pypdfium2", "openpyxl", "snowballstemmer", "rapidfuzz", "starlette",
                     "pydantic", "anyio", "h11", "pywebview", "pystray", "pillow", "six")
BINARY_PACKAGES = ("numpy", "pydantic-core", "pypdfium2", "psutil", "rapidfuzz", "pillow")     # у них колесо обязано быть win_amd64
README_INSTALL = """\
{app} — комплект установки / setup package
============================================

RU
  1. Распакуйте архив целиком в любую папку и запустите Install.bat (права администратора не нужны).
  2. Скрипт спросит папку установки, при необходимости установит Python {python} для текущего пользователя, создаст в папке
     виртуальное окружение .venv и поставит библиотеки из папки wheels (интернет не нужен).
  3. Запуск: Start.bat в папке установки или ярлык {app}. Остановить: Start.bat --quit. Журнал: data\\logs\\start.log.
  4. Docling и Ollama в комплект не входят — они настраиваются в разделах «Подготовка документов» и «Параметры моделей».
  5. Обновление: запустите Install.bat и укажите ту же папку — программа и .venv заменятся, папка data сохранится.
  6. Удаление: удалите папку установки (Python {python} при желании — в «Параметры → Приложения»).
  Без диалогов: Install.bat --target D:\\{app} --yes

EN
  1. Unpack the whole archive anywhere and run Install.bat (no administrator rights needed).
  2. The script asks for the install folder, installs Python {python} for the current user if it is missing, creates a .venv
     virtual environment in that folder and installs the libraries from the wheels folder (no internet needed).
  3. Start with Start.bat in the install folder or the {app} shortcut. Stop: Start.bat --quit. Log: data\\logs\\start.log.
  4. Docling and Ollama are not included; set them up on the Document preparation and Model parameters pages.
  5. To update, run Install.bat again and choose the same folder: the program and .venv are replaced, data is kept.
  6. To uninstall, delete the install folder (and Python {python} in Settings → Apps if you want).
  Unattended: Install.bat --target D:\\{app} --yes
"""


# --- состав ------------------------------------------------------------------------------------------------
def collect_files(root: Path = ROOT) -> list[Path]:
    """Файлы программы относительно `root` (отсортированы)."""
    out: list[Path] = []
    for d in INCLUDE_DIRS:
        base = root / d
        for p in sorted(base.rglob("*")) if base.exists() else []:
            if p.is_file() and not (set(p.relative_to(root).parts) & SKIP_PARTS) and p.suffix not in SKIP_SUFFIXES:
                out.append(p.relative_to(root))
    for f in INCLUDE_FILES:
        if (root / f).is_file():
            out.append(Path(f))
    for f in INCLUDE_TOOLS:
        if (root / "tools" / f).is_file():
            out.append(Path("tools") / f)
    return out


def copy_program(program: Path, root: Path = ROOT) -> list[Path]:
    files = collect_files(root)
    for rel in files:
        dst = program / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(root / rel, dst)
    return files


# --- Python и колёса ---------------------------------------------------------------------------------------------
def download(url: str, dest: Path, opener: Callable = urllib.request.urlopen) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    with opener(url, timeout=120) as r, dest.open("wb") as fh:
        shutil.copyfileobj(r, fh)
    return dest


def fetch_wheels(py_short: str, dest: Path, requirements: Path, run: Callable = subprocess.run) -> list[Path]:
    """Колёса под Windows x64: зависимости программы (с транзитивными), pywebview и его цепочка; чистые sdist собираются в колесо."""
    dest.mkdir(parents=True, exist_ok=True)
    reqs = cw.read_requirements(requirements)
    r = run(cw.pip_download_cmd(py_short, dest, reqs, no_deps=False), capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(f"не скачались зависимости: {(r.stderr or '')[-400:]}")
    for pkg in cw.WIN_EXTRAS:
        r = run(cw.pip_download_cmd(py_short, dest, [pkg], no_deps=True), capture_output=True, text=True)
        if r.returncode:
            raise RuntimeError(f"не скачалось колесо {pkg}: {(r.stderr or '')[-300:]}")
    for pkg in cw.PURE_SDIST_OK:
        r = run(cw.pip_download_cmd(py_short, dest, [pkg], no_deps=True), capture_output=True, text=True)
        if r.returncode:                          # колеса нет — чистый Python: собираем колесо здесь
            r = run([sys.executable, "-m", "pip", "wheel", "--no-deps", "-w", str(dest), "-q", "--disable-pip-version-check", pkg],
                    capture_output=True, text=True)
            if r.returncode:
                raise RuntimeError(f"не собралось колесо {pkg}: {(r.stderr or '')[-300:]}")
    return sorted(dest.glob("*.whl"))


def wheel_package(wheel: Path) -> str:
    """Имя пакета из имени колеса: `pydantic_core-2.1-cp312-…whl` → `pydantic-core`."""
    return wheel.name.split("-")[0].lower().replace("_", "-")


# --- лицензии, манифест, проверка -------------------------------------------------------------------------------------
def collect_licenses(wheels: list[Path], dst: Path) -> int:
    """Лицензии пакетов прямо из колёс (`*.dist-info`: LICENSE*, COPYING*, NOTICE*, всё из `licenses/`) → dst/<пакет>/.
    Если файлов лицензии нет — строка `License` из METADATA, чтобы пакет не остался без следа."""
    n = 0
    for wheel in sorted(wheels):
        with zipfile.ZipFile(wheel) as z:
            infos = sorted({m.split("/")[0] for m in z.namelist() if m.split("/")[0].endswith(".dist-info")})
            for info in infos:
                name = info[: -len(".dist-info")]
                found = 0
                for member in z.namelist():
                    parts = member.split("/")
                    if parts[0] != info or member.endswith("/"):
                        continue
                    if re.match(r"(LICEN[CS]E|COPYING|NOTICE|AUTHORS)", parts[-1], re.I) or "licenses" in {x.lower() for x in parts[1:-1]}:
                        flat = "__".join(x for x in parts[1:] if x.lower() != "licenses")
                        target = dst / name / flat
                        target.parent.mkdir(parents=True, exist_ok=True)
                        target.write_bytes(z.read(member))
                        found += 1
                n += found
                if not found and f"{info}/METADATA" in z.namelist():
                    meta = z.read(f"{info}/METADATA").decode("utf-8", errors="replace")
                    line = next((ln for ln in meta.splitlines() if ln.lower().startswith(("license", "classifier: license"))), "")
                    (dst / name).mkdir(parents=True, exist_ok=True)
                    (dst / name / "LICENSE-from-METADATA.txt").write_text(f"{name}: {line or 'license text is not distributed with the wheel'}\n", encoding="utf-8")
                    n += 1
    return n


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def write_manifest(out: Path, version: str, py_version: str) -> Path:
    files = [p for p in sorted(out.rglob("*")) if p.is_file() and p.name != "manifest.json"]
    body = {"name": PACKAGE_NAME, "app_name": APP_NAME, "version": version, "python": py_version, "built": time.strftime("%Y-%m-%d %H:%M:%S"),
            "files": [{"path": p.relative_to(out).as_posix(), "size": p.stat().st_size, "sha256": sha256(p)} for p in files]}
    path = out / "manifest.json"
    path.write_text(json.dumps(body, ensure_ascii=False, indent=1), encoding="utf-8")
    return path


def verify_bundle(out: Path) -> list[str]:
    """Структурная проверка комплекта; возвращает список проблем (пусто — комплект цел)."""
    problems: list[str] = []
    for need in ("Install.bat", "install.py", "PYTHON_VERSION", "README-INSTALL.txt", "manifest.json", "program/start.py", "program/Start.bat",
                 "program/app/main.py", "program/static/index.html", "program/static/img/icon.ico", "program/i18n/ru.json",
                 "program/i18n/en.json", "program/workers/docling_worker.py", "program/requirements.txt", "program/PYTHON_VERSION"):
        if not (out / need).exists():
            problems.append(f"нет файла {need}")
    version_file = out / "PYTHON_VERSION"
    py_version = version_file.read_text(encoding="utf-8").strip() if version_file.is_file() else ""
    if py_version:
        if not (out / "python" / f"python-{py_version}-amd64.exe").is_file():
            problems.append(f"нет установщика python/python-{py_version}-amd64.exe")
        if (out / "program" / "PYTHON_VERSION").is_file() and (out / "program" / "PYTHON_VERSION").read_text(encoding="utf-8").strip() != py_version:
            problems.append("PYTHON_VERSION программы не совпадает с версией комплекта")
    short = "cp" + "".join(py_version.split(".")[:2])
    wheels = sorted((out / "wheels").glob("*.whl")) if (out / "wheels").is_dir() else []
    have = {wheel_package(w) for w in wheels}
    for pkg in REQUIRED_PACKAGES:
        if pkg.replace("_", "-") not in have:
            problems.append(f"в wheels нет пакета {pkg}")
    for w in wheels:
        _, abi, platform = w.stem.split("-")[-3:]
        if wheel_package(w) in BINARY_PACKAGES and not (platform == "win_amd64" and abi in (short, "abi3", "none")):
            problems.append(f"колесо {w.name} не для Windows x64 / {short}")
    for bad in ("tests", "reports", ".venv", "node_modules", "data"):
        if (out / "program" / bad).exists():
            problems.append(f"в программе лишняя папка {bad}")
    if any(out.rglob("__pycache__")):
        problems.append("в комплекте есть __pycache__")
    mf = out / "manifest.json"
    if mf.exists():
        for f in json.loads(mf.read_text(encoding="utf-8"))["files"]:
            p = out / f["path"]
            if not p.is_file():
                problems.append(f"нет файла из манифеста: {f['path']}")
            elif p.stat().st_size != f["size"] or sha256(p) != f["sha256"]:
                problems.append(f"файл изменён: {f['path']}")
    return problems


def make_zip(out: Path) -> Path:
    z = out.with_suffix(".zip")
    with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for p in sorted(out.rglob("*")):
            if p.is_file():
                zf.write(p, Path(out.name) / p.relative_to(out))
    return z


# --- основной сценарий --------------------------------------------------------------------------------------------------
def build(out: Path, *, py_version: str | None = None, python_installer: Path | None = None, wheels_dir: Path | None = None,
          root: Path = ROOT, run: Callable = subprocess.run, log: Callable[[str], None] = print) -> Path:
    from app import __version__
    py_version = py_version or target_python_version(root)
    short = ".".join(py_version.split(".")[:2])
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    program = out / "program"
    files = copy_program(program, root)
    log(f"программа: {len(files)} файлов")
    for name in INSTALLER_FILES:
        shutil.copy2(INSTALLER_DIR / name, out / name)
    (out / "PYTHON_VERSION").write_text(py_version + "\n", encoding="utf-8")
    (program / "PYTHON_VERSION").write_text(py_version + "\n", encoding="utf-8")       # программа знает целевую версию (предупреждение при несовпадении)
    (out / "README-INSTALL.txt").write_text(README_INSTALL.format(python=py_version, app=APP_NAME), encoding="utf-8")
    tmp = Path(tempfile.mkdtemp(prefix=f"{APP_SLUG}-build-"))
    try:
        installer = out / "python" / f"python-{py_version}-amd64.exe"
        installer.parent.mkdir()
        if python_installer is not None:
            shutil.copy2(python_installer, installer)
        else:
            download(PY_INSTALLER_URL.format(v=py_version), installer)
            log(f"скачан установщик Python {py_version}")
        wheels_path = wheels_dir if wheels_dir is not None else tmp / "wheels"
        wheels = sorted(wheels_path.glob("*.whl")) if wheels_dir is not None else fetch_wheels(short, wheels_path, root / "requirements.txt", run)
        (out / "wheels").mkdir()
        for w in wheels:
            shutil.copy2(w, out / "wheels" / w.name)
        log(f"колёса: {len(wheels)}")
        log(f"лицензий скопировано: {collect_licenses(wheels, program / 'LICENSES')}")
        write_manifest(out, __version__, py_version)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    problems = verify_bundle(out)
    if problems:
        raise RuntimeError("комплект собран с проблемами:\n  " + "\n  ".join(problems))
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, default=ROOT / "dist" / PACKAGE_NAME)
    ap.add_argument("--python-version", help="версия Python для комплекта (по умолчанию — из файла PYTHON_VERSION)")
    ap.add_argument("--python-installer", type=Path, help="уже скачанный python-3.x.y-amd64.exe")
    ap.add_argument("--wheels-dir", type=Path, help="папка с готовыми колёсами (без обращения к PyPI)")
    ap.add_argument("--zip", action="store_true", help="упаковать комплект в .zip")
    ap.add_argument("--verify", type=Path, metavar="DIR", help="только проверить готовый комплект")
    a = ap.parse_args(argv)
    if a.verify:
        problems = verify_bundle(a.verify)
        print("\n".join(problems) if problems else "комплект цел")
        return 1 if problems else 0
    try:
        out = build(a.out, py_version=a.python_version, python_installer=a.python_installer, wheels_dir=a.wheels_dir)
    except Exception as exc:  # noqa: BLE001
        print(f"ОШИБКА: {exc}", file=sys.stderr)
        return 1
    size = sum(p.stat().st_size for p in out.rglob("*") if p.is_file()) / 2**20
    print(f"Готово: {out} ({size:.0f} МБ)")
    if a.zip:
        z = make_zip(out)
        print(f"Архив: {z} ({z.stat().st_size / 2**20:.0f} МБ)")
    print("На ПК с Windows: распакуйте и запустите Install.bat")
    return 0


if __name__ == "__main__":
    sys.exit(main())
