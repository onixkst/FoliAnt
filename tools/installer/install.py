#!/usr/bin/env python3
"""Установка программы из комплекта: спрашивает папку, копирует программу, создаёт venv и ставит колёса без интернета.

Запускается из `Install.bat` интерпретатором нужной версии Python (см. PYTHON_VERSION). Права администратора не нужны.

  python install.py                         # спросит папку установки
  python install.py --target D:\\Programs\\App     # без вопроса о папке
  python install.py --yes --no-shortcuts    # без вопросов вообще (папка по умолчанию, без ярлыков)
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent
CODE_DIRS = ("app", "static", "i18n", "workers", "tools", "LICENSES")    # заменяются при обновлении; data и .venv не трогаются
SMOKE_MODULES = ("fastapi", "uvicorn", "httpx", "numpy", "psutil", "pypdfium2", "openpyxl", "snowballstemmer", "rapidfuzz", "app.main")
DEFAULT_APP_NAME = "App"      # запасное имя, если в manifest.json его нет
_tag = ""                      # «Название@Версия» для префикса сообщений; заполняется после чтения manifest.json


class InstallError(RuntimeError):
    """Понятная пользователю причина, по которой установка остановлена."""


def say(message: str) -> None:
    print(f"{_tag}: {message}" if _tag else message, flush=True)


def app_name(manifest: dict) -> str:
    """Название программы из manifest.json (поле app_name; в старых комплектах — имя комплекта без «-setup»)."""
    return manifest.get("app_name") or str(manifest.get("name", "")).removesuffix("-setup") or DEFAULT_APP_NAME


def load_manifest(package: Path = PACKAGE) -> dict:
    path = package / "manifest.json"
    if not path.is_file():
        raise InstallError("в комплекте нет manifest.json — распакуйте архив полностью и запустите Install.bat снова")
    return json.loads(path.read_text(encoding="utf-8"))


def default_target(name: str = DEFAULT_APP_NAME) -> Path:
    base = os.environ.get("LOCALAPPDATA")
    return Path(base) / name if base else Path.home() / name


def ask(question: str, default: str, input_fn: Callable[[str], str]) -> str:
    answer = input_fn(f"{question} [{default}]: ").strip().strip('"')
    return answer or default


def confirm(question: str, default: bool, input_fn: Callable[[str], str]) -> bool:
    hint = "Д/н" if default else "д/Н"
    answer = input_fn(f"{question} [{hint}]: ").strip().lower()
    return default if not answer else answer in ("д", "да", "y", "yes")


def check_target(target: Path, package: Path = PACKAGE) -> str | None:
    """Текст ошибки, если в эту папку ставить нельзя; иначе None."""
    if target.exists() and not target.is_dir():
        return "это файл, а не папка"
    resolved = target.resolve()
    if resolved == package.resolve() or package.resolve() in resolved.parents:
        return "нельзя устанавливать внутрь папки самого комплекта"
    return None


def is_previous_install(target: Path) -> bool:
    return (target / "start.py").is_file() and (target / "app").is_dir()


def choose_target(args: argparse.Namespace, input_fn: Callable[[str], str], package: Path = PACKAGE, name: str = DEFAULT_APP_NAME) -> Path:
    default = str(default_target(name))
    while True:
        raw = args.target or (default if args.yes else ask(f"Куда установить {name}?", default, input_fn))
        target = Path(raw).expanduser()
        problem = check_target(target, package)
        if problem is None and target.is_dir() and any(target.iterdir()) and not is_previous_install(target) and not args.yes:
            if not confirm(f"Папка {target} не пуста и не похожа на установленную программу. Продолжить?", False, input_fn):
                problem = "выберите другую папку"
        if problem is None:
            return target
        say(f"Папка {target}: {problem}.")
        if args.target or args.yes:
            raise InstallError(f"папка установки не подходит: {problem}")
        args.target = None


def copy_program(program: Path, target: Path) -> int:
    """Скопировать программу; прежние файлы программы заменяются, данные пользователя (data) остаются на месте."""
    target.mkdir(parents=True, exist_ok=True)
    for name in CODE_DIRS:
        shutil.rmtree(target / name, ignore_errors=True)
    count = 0
    for src in sorted(program.rglob("*")):
        if src.is_file():
            dst = target / src.relative_to(program)
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            count += 1
    (target / "data").mkdir(exist_ok=True)
    return count


def venv_python(venv: Path) -> Path:
    return venv / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")


def run(cmd: list[str], *, cwd: Path | None = None, runner: Callable = subprocess.run) -> None:
    result = runner(cmd, cwd=cwd)
    if result.returncode:
        raise InstallError(f"команда завершилась с кодом {result.returncode}: {' '.join(cmd[:4])} …")


def create_venv(venv: Path, runner: Callable = subprocess.run) -> Path:
    if venv.exists():
        shutil.rmtree(venv)
    run([sys.executable, "-m", "venv", str(venv)], runner=runner)
    return venv_python(venv)


def install_wheels(py: Path, wheels: Path, requirements: Path, runner: Callable = subprocess.run) -> None:
    run([str(py), "-m", "pip", "install", "--no-index", "--find-links", str(wheels), "--disable-pip-version-check",
         "--no-warn-script-location", "-r", str(requirements)], runner=runner)


def smoke_test(py: Path, target: Path, runner: Callable = subprocess.run) -> None:
    code = "; ".join(f"import {m}" for m in SMOKE_MODULES)
    run([str(py), "-X", "utf8", "-c", code], cwd=target, runner=runner)


def shortcut_script(name: str, exe: Path, args: str, workdir: Path, icon: Path) -> str:
    """PowerShell, создающий ярлык в меню «Пуск» и на рабочем столе."""
    def q(value: object) -> str:
        return "'" + str(value).replace("'", "''") + "'"
    return (
        "$sh = New-Object -ComObject WScript.Shell; "
        f"foreach ($dir in @([Environment]::GetFolderPath('Programs'), [Environment]::GetFolderPath('Desktop'))) {{ "
        f"$lnk = $sh.CreateShortcut((Join-Path $dir ({q(name)} + '.lnk'))); "
        f"$lnk.TargetPath = {q(exe)}; $lnk.Arguments = {q(args)}; $lnk.WorkingDirectory = {q(workdir)}; "
        f"$lnk.IconLocation = {q(icon)}; $lnk.Description = {q(name)}; $lnk.Save() }}"
    )


def create_shortcuts(target: Path, py_dir: Path, runner: Callable = subprocess.run, name: str = DEFAULT_APP_NAME) -> bool:
    if sys.platform != "win32":
        return False
    pythonw = py_dir / "pythonw.exe"
    script = shortcut_script(name, pythonw, "-X utf8 start.py", target, target / "static" / "img" / "icon.ico")
    result = runner(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script])
    return result.returncode == 0


def main(argv: list[str] | None = None, input_fn: Callable[[str], str] = input, runner: Callable = subprocess.run,
         package: Path = PACKAGE) -> int:
    global _tag
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--target", help="папка установки (без вопроса)")
    ap.add_argument("--yes", action="store_true", help="не задавать вопросов: папка по умолчанию, ярлыки создаются, если не указано --no-shortcuts")
    ap.add_argument("--no-shortcuts", action="store_true", help="не создавать ярлыки")
    ap.add_argument("--allow-other-python", action="store_true", help="не проверять версию Python (для разработки)")
    args = ap.parse_args(argv)
    try:
        manifest = load_manifest(package)
        want = tuple(int(x) for x in manifest["python"].split(".")[:2])
        if tuple(sys.version_info[:2]) != want and not args.allow_other_python:
            raise InstallError(f"нужен Python {want[0]}.{want[1]}, а запущен {sys.version.split()[0]}; запустите Install.bat")
        name = app_name(manifest)
        _tag = f"{name}@{manifest['version']}"
        say(f"установка (Python {manifest['python']}, офлайн)")
        target = choose_target(args, input_fn, package, name)
        shortcuts = not args.no_shortcuts and sys.platform == "win32" and (
            args.yes or confirm(f"Создать ярлыки {name} в меню «Пуск» и на рабочем столе?", True, input_fn))

        say("1/4  Копирую программу…")
        files = copy_program(package / "program", target)
        say(f"     файлов: {files}")
        say("2/4  Создаю виртуальное окружение (.venv)…")
        py = create_venv(target / ".venv", runner)
        say("3/4  Устанавливаю библиотеки из комплекта (интернет не нужен)…")
        install_wheels(py, package / "wheels", target / "requirements.txt", runner)
        say("4/4  Проверяю, что программа запускается…")
        smoke_test(py, target, runner)
        if shortcuts:
            say("Ярлыки: " + ("созданы" if create_shortcuts(target, py.parent, runner, name) else "не удалось создать (запускайте Start.bat)"))
    except InstallError as exc:
        say(f"ОШИБКА: {exc}")
        return 1
    except KeyboardInterrupt:
        say("Установка прервана.")
        return 130
    say(f"\nГотово: {target}\nЗапуск: Start.bat в этой папке или ярлык {name}. Данные программы хранятся в {target / 'data'}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
