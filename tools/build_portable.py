#!/usr/bin/env python3
"""Сборка переносимого комплекта DocLens для Windows (п. 15 ТЗ): без установки и прав администратора.

  python tools/build_portable.py                       # dist/DocLens-portable (встроенный Python 3.12 + колёса из PyPI)
  python tools/build_portable.py --zip                 # ещё и dist/DocLens-portable.zip
  python tools/build_portable.py --python-dir C:\\Python312        # взять готовый Python вместо встроенного
  python tools/build_portable.py --wheels-dir wheels --embed-zip python-3.12.10-embed-amd64.zip   # без интернета (всё уже скачано)
  python tools/build_portable.py --verify dist/DocLens-portable    # только проверить готовый комплект

Собирается на ПК с интернетом (подойдёт и Linux: колёса качаются под win_amd64, ничего не запускается) и переносится на офлайн-ПК.
Docling и модели Ollama в комплект НЕ входят. Состав: программа (app/, static/, i18n/, workers/, start.py, Start.bat),
`python/` (встроенный Python с уже распакованными колёсами в Lib/site-packages — pip на целевом ПК не нужен),
`LICENSES/`, `manifest.json` (хеши файлов), `README-PORTABLE.txt`.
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

DEFAULT_PY = "3.12.10"
EMBED_URL = "https://www.python.org/ftp/python/{v}/python-{v}-embed-amd64.zip"
# Что входит в комплект (остальное — тесты, отчёты, данные, окружения — нет)
INCLUDE_DIRS = ("app", "static", "i18n", "workers")
INCLUDE_FILES = ("start.py", "Start.bat", "Setup.bat", "requirements.txt", "README.md", "TZ.md", "THIRD_PARTY_LICENSES.txt", "VERIFY_ON_PC.md")
INCLUDE_TOOLS = ("verify_env.py", "docling_probe.py", "check_wheels.py", "build_portable.py")
SKIP_PARTS = {"__pycache__", ".pytest_cache", ".venv", "node_modules"}
SKIP_SUFFIXES = {".pyc", ".pyo", ".db", ".db-wal", ".db-shm"}
REQUIRED_PACKAGES = ("fastapi", "uvicorn", "httpx", "numpy", "psutil", "pypdfium2", "openpyxl", "snowballstemmer", "rapidfuzz", "starlette",
                     "pydantic", "anyio", "h11")
PORTABLE_README = """\
DocLens — переносимый комплект / portable bundle
=================================================

RU
  1. Распакуйте папку куда угодно (права администратора не нужны, в систему ничего не ставится).
  2. Запустите Start.bat. Окно откроется само (pywebview/WebView2, иначе Edge/Chrome в режиме приложения, иначе браузер).
  3. Docling и Ollama в комплект не входят — они уже настроены на этом ПК: в разделах «Docling» и «Модели» программа
     только проверяет их наличие. Без них работают «Точные слова» по готовым .md и просмотр результатов.
  4. Данные (база, журналы, экспорт, профили) лежат в папке data рядом: для переноса на другой ПК скопируйте её вместе с программой
     либо экспортируйте профиль настроек (Настройки → Профили).
  Остановить: Start.bat --quit. Отладка с консолью: Start.bat --console. Журнал: data\\logs\\start.log.
  Проверка окружения: python\\python.exe tools\\verify_env.py --skip-server

EN
  1. Unpack the folder anywhere (no administrator rights, nothing is installed system-wide).
  2. Run Start.bat. The window opens by itself (pywebview/WebView2, else Edge/Chrome app mode, else the browser).
  3. Docling and Ollama are not included — they are already set up on this PC; the Docling and Models pages only check them.
  4. Data (database, logs, exports, profiles) lives in the data folder next to the program.
  Stop: Start.bat --quit. Debug with a console: Start.bat --console. Log: data\\logs\\start.log.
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


def copy_app(out: Path, root: Path = ROOT) -> list[Path]:
    files = collect_files(root)
    for rel in files:
        dst = out / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(root / rel, dst)
    (out / "data").mkdir(exist_ok=True)         # папка данных создаётся сразу (путь известен, права — у пользователя)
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


def patch_pth(py_dir: Path) -> Path:
    """`python3XX._pth` встроенного Python: включить site-packages и `import site` (без этого пакеты не находятся)."""
    pth = next(iter(py_dir.glob("python*._pth")), None)
    if pth is None:
        raise FileNotFoundError("в папке Python нет python3XX._pth (это не встроенный дистрибутив)")
    lines = [ln for ln in pth.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
    lines = [ln for ln in lines if ln.strip() != "import site"]
    if "Lib\\site-packages" not in lines:
        lines.append("Lib\\site-packages")
    lines.append("import site")
    pth.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return pth


def unpack_wheel(wheel: Path, site: Path) -> list[str]:
    """Колесо — zip: распаковка в site-packages равна установке (pip на целевом ПК не нужен). Возвращает верхние имена."""
    with zipfile.ZipFile(wheel) as z:
        z.extractall(site)
        return sorted({n.split("/")[0] for n in z.namelist() if not n.split("/")[0].endswith(".dist-info")})


def install_python(out: Path, *, embed_zip: Path | None, python_dir: Path | None, wheels: list[Path]) -> Path:
    py = out / "python"
    if py.exists():
        shutil.rmtree(py)
    if python_dir is not None:
        shutil.copytree(python_dir, py, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "Doc", "tcl", "test", "tests", "Scripts"))
    elif embed_zip is not None:
        with zipfile.ZipFile(embed_zip) as z:
            z.extractall(py)
        patch_pth(py)
    else:
        raise ValueError("нужен --embed-zip или --python-dir")
    site = py / "Lib" / "site-packages"
    site.mkdir(parents=True, exist_ok=True)
    for w in wheels:
        unpack_wheel(w, site)
    return py


# --- лицензии, манифест, проверка -------------------------------------------------------------------------------------
def collect_licenses(out: Path) -> int:
    """Лицензии пакетов из `*.dist-info` (LICENSE*, COPYING*, NOTICE*, всё из `licenses/`) → LICENSES/<пакет>/.
    Если файлов лицензии нет — строка `License` из METADATA, чтобы пакет не остался без следа."""
    dst = out / "LICENSES"
    n = 0
    site = out / "python" / "Lib" / "site-packages"
    for info in sorted(site.glob("*.dist-info")) if site.exists() else []:
        name = info.name[: -len(".dist-info")]
        files = [p for p in info.rglob("*") if p.is_file() and (re.match(r"(LICEN[CS]E|COPYING|NOTICE|AUTHORS)", p.name, re.I)
                                                                   or "licenses" in {x.lower() for x in p.relative_to(info).parts[:-1]})]
        for p in files:
            rel = p.relative_to(info)
            flat = "__".join(x for x in rel.parts if x.lower() != "licenses")
            target = dst / name / flat
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, target)
            n += 1
        if not files:
            meta = info / "METADATA"
            line = next((ln for ln in meta.read_text(encoding="utf-8", errors="replace").splitlines() if ln.lower().startswith(("license", "classifier: license"))), "")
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
    files = [p for p in sorted(out.rglob("*")) if p.is_file() and p.name != "manifest.json" and "data" not in p.relative_to(out).parts[:1]]
    body = {"name": "DocLens-portable", "version": version, "python": py_version, "built": time.strftime("%Y-%m-%d %H:%M:%S"),
            "files": [{"path": p.relative_to(out).as_posix(), "size": p.stat().st_size, "sha256": sha256(p)} for p in files]}
    path = out / "manifest.json"
    path.write_text(json.dumps(body, ensure_ascii=False, indent=1), encoding="utf-8")
    return path


def verify_bundle(out: Path) -> list[str]:
    """Структурная проверка комплекта; возвращает список проблем (пусто — комплект цел)."""
    problems: list[str] = []
    for need in ("start.py", "Start.bat", "app/main.py", "static/index.html", "i18n/ru.json", "i18n/en.json", "workers/docling_worker.py",
                 "manifest.json", "README-PORTABLE.txt"):
        if not (out / need).exists():
            problems.append(f"нет файла {need}")
    py = out / "python"
    for exe in ("python.exe", "pythonw.exe"):
        if not (py / exe).exists():
            problems.append(f"нет python/{exe}")
    pth = next(iter(py.glob("python*._pth")), None) if py.exists() else None
    if pth is not None:
        lines = [ln.strip() for ln in pth.read_text(encoding="utf-8").splitlines()]
        if "import site" not in lines or "Lib\\site-packages" not in lines:
            problems.append("в python3XX._pth не включены site-packages")
    site = py / "Lib" / "site-packages"
    have = {p.name.split("-")[0].lower().replace("_", "-") for p in site.glob("*.dist-info")} if site.exists() else set()
    for pkg in REQUIRED_PACKAGES:
        if pkg.replace("_", "-") not in have:
            problems.append(f"в python нет пакета {pkg}")
    if not list(site.glob("numpy/**/*.pyd")) and site.exists() and "numpy" in have:
        problems.append("у numpy нет бинарных модулей .pyd (колесо не для Windows?)")
    for bad in ("tests", "reports", ".venv", "node_modules"):
        if (out / bad).exists():
            problems.append(f"в комплекте лишняя папка {bad}")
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


def smoke_command(out: Path) -> list[str]:
    """Команда проверки импортов встроенным Python (запускается на Windows: `--smoke`)."""
    mods = ["fastapi", "uvicorn", "httpx", "numpy", "psutil", "pypdfium2", "openpyxl", "snowballstemmer", "rapidfuzz", "app.main"]
    code = "import sys; sys.path.insert(0, r'%s'); " % out + "; ".join(f"import {m}" for m in mods) + "; print('SMOKE OK')"
    return [str(out / "python" / "python.exe"), "-X", "utf8", "-c", code]


def make_zip(out: Path) -> Path:
    z = out.with_suffix(".zip")
    with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for p in sorted(out.rglob("*")):
            if p.is_file():
                zf.write(p, Path(out.name) / p.relative_to(out))
    return z


# --- основной сценарий --------------------------------------------------------------------------------------------------
def build(out: Path, *, py_version: str = DEFAULT_PY, embed_zip: Path | None = None, python_dir: Path | None = None,
          wheels_dir: Path | None = None, root: Path = ROOT, run: Callable = subprocess.run,
          log: Callable[[str], None] = print) -> Path:
    from app import __version__
    short = ".".join(py_version.split(".")[:2])
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    files = copy_app(out, root)
    log(f"программа: {len(files)} файлов")
    tmp = Path(tempfile.mkdtemp(prefix="doclens-build-"))
    try:
        if python_dir is None and embed_zip is None:
            embed_zip = download(EMBED_URL.format(v=py_version), tmp / "embed.zip")
            log(f"скачан встроенный Python {py_version}")
        wheels_path = wheels_dir if wheels_dir is not None else tmp / "wheels"
        wheels = sorted(wheels_path.glob("*.whl")) if wheels_dir is not None else fetch_wheels(short, wheels_path, root / "requirements.txt", run)
        log(f"колёса: {len(wheels)}")
        install_python(out, embed_zip=embed_zip, python_dir=python_dir, wheels=wheels)
        log(f"лицензий скопировано: {collect_licenses(out)}")
        (out / "README-PORTABLE.txt").write_text(PORTABLE_README, encoding="utf-8")
        write_manifest(out, __version__, py_version)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    problems = verify_bundle(out)
    if problems:
        raise RuntimeError("комплект собран с проблемами:\n  " + "\n  ".join(problems))
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, default=ROOT / "dist" / "DocLens-portable")
    ap.add_argument("--python-version", default=DEFAULT_PY, help=f"встроенный Python (по умолчанию {DEFAULT_PY})")
    ap.add_argument("--embed-zip", type=Path, help="уже скачанный python-3.x.y-embed-amd64.zip")
    ap.add_argument("--python-dir", type=Path, help="готовая папка Python вместо встроенного дистрибутива")
    ap.add_argument("--wheels-dir", type=Path, help="папка с готовыми колёсами (без обращения к PyPI)")
    ap.add_argument("--zip", action="store_true", help="упаковать комплект в .zip")
    ap.add_argument("--verify", type=Path, metavar="DIR", help="только проверить готовый комплект")
    ap.add_argument("--smoke", action="store_true", help="после проверки импортировать модули встроенным Python (на Windows)")
    a = ap.parse_args(argv)
    if a.verify:
        problems = verify_bundle(a.verify)
        print("\n".join(problems) if problems else "комплект цел")
        if not problems and a.smoke:
            r = subprocess.run(smoke_command(a.verify), capture_output=True, text=True)
            print(r.stdout + r.stderr)
            return r.returncode
        return 1 if problems else 0
    try:
        out = build(a.out, py_version=a.python_version, embed_zip=a.embed_zip, python_dir=a.python_dir, wheels_dir=a.wheels_dir)
    except Exception as exc:  # noqa: BLE001
        print(f"ОШИБКА: {exc}", file=sys.stderr)
        return 1
    size = sum(p.stat().st_size for p in out.rglob("*") if p.is_file()) / 2**20
    print(f"Готово: {out} ({size:.0f} МБ)")
    if a.zip:
        z = make_zip(out)
        print(f"Архив: {z} ({z.stat().st_size / 2**20:.0f} МБ)")
    print(f"Проверка на Windows: python tools\\build_portable.py --verify {out} --smoke")
    return 0


if __name__ == "__main__":
    sys.exit(main())
