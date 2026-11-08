"""Название и версия программы берутся только из app/__init__.py: консоль, журнал, HTTP, интерфейс."""
from __future__ import annotations

import ast
import logging
import re
import sys
from pathlib import Path

import pytest

import app
from app import APP_NAME, APP_SLUG, APP_TAG, __version__
from app.console import ConsoleFormatter, file_formatter, say

ROOT = Path(__file__).resolve().parent.parent
# Служебные идентификаторы обмена между Python и JS внутри окна; для пользователя не видны.
INTERNAL_IDS = ("foliant-exit-request", "__foliantDrop")


def test_tag_and_slug_are_derived_from_name_and_version():
    assert APP_TAG == f"{APP_NAME}@{__version__}"
    assert re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", APP_SLUG)
    assert app.get_logger().name == APP_SLUG and app.get_logger("exit").name == f"{APP_SLUG}.exit"


def test_say_prefixes_messages_with_name_and_version(capsys):
    say("готово")
    say("ошибка", file=sys.stderr)
    cap = capsys.readouterr()
    assert cap.out == f"{APP_TAG}: готово\n" and cap.err == f"{APP_TAG}: ошибка\n"


def test_console_formatter_shows_level_only_for_problems():
    f = ConsoleFormatter()
    mk = lambda lvl, msg: logging.LogRecord("x", lvl, __file__, 1, msg, None, None)  # noqa: E731
    assert f.format(mk(logging.INFO, "запуск")) == f"{APP_TAG}: запуск"
    assert f.format(mk(logging.WARNING, "осторожно")) == f"{APP_TAG}: [WARNING] осторожно"
    line = file_formatter().format(mk(logging.ERROR, "сбой"))
    assert f" {APP_TAG} ERROR x: сбой" in line


def test_start_logging_writes_tagged_lines(tmp_path, capsys):
    sys.path.insert(0, str(ROOT))
    import start
    start.setup_logging(tmp_path)
    try:
        app.get_logger("check").info("проверка")
        app.get_logger("check").warning("внимание")
    finally:
        logging.shutdown()
        logging.getLogger().handlers.clear()
    err = capsys.readouterr().err
    assert f"{APP_TAG}: проверка" in err and f"{APP_TAG}: [WARNING] внимание" in err
    log = (tmp_path / "start.log").read_text(encoding="utf-8")
    assert f"{APP_TAG} INFO {APP_SLUG}.check: проверка" in log


def test_index_title_and_system_info_use_the_name(client):
    page = client.get("/").text
    assert f"<title>{APP_NAME}</title>" in page and "{{" not in page
    info = client.get("/api/system/info").json()
    assert info["name"] == APP_NAME and info["version"] == __version__
    assert client.get("/api/ping").json()["app"] == APP_SLUG


def test_memory_api_reports_machine_ram(client):
    ram = client.get("/api/system/memory").json()["ram"]
    assert ram["total_mb"] > 0 and 0 <= ram["used_mb"] <= ram["total_mb"] and 0 <= ram["available_mb"] <= ram["total_mb"]
    assert 0 <= ram["percent"] <= 100 and ram["swap_used_mb"] <= max(ram["swap_total_mb"], ram["swap_used_mb"])


def _string_literals(path: Path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    docstrings = {id(n.body[0].value) for n in ast.walk(tree)
                  if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and n.body
                  and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant)}
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings:
            yield node.lineno, node.value


@pytest.mark.parametrize("path", sorted([*(ROOT / "app").rglob("*.py"), ROOT / "start.py"]), ids=lambda p: str(p.relative_to(ROOT)))
def test_python_code_does_not_hardcode_the_program_name(path):
    if path == ROOT / "app" / "__init__.py":
        return
    bad = [(n, s) for n, s in _string_literals(path) if APP_NAME.lower() in s.lower() and not any(i in s for i in INTERNAL_IDS)]
    assert not bad, f"{path.relative_to(ROOT)}: название зашито в строках {bad}"


def test_static_does_not_hardcode_the_program_name():
    files = [p for p in (ROOT / "static").rglob("*") if p.is_file() and "vendor" not in p.parts and p.suffix in {".js", ".html", ".css", ".svg"}]
    assert files
    bad = [str(p.relative_to(ROOT)) for p in files if APP_NAME in p.read_text(encoding="utf-8")]
    assert not bad, f"название зашито в {bad}: берите state.sys.name / {{app}} в i18n"


def test_i18n_texts_use_the_app_placeholder():
    import json
    for name in ("ru.json", "en.json", "help.ru.json", "help.en.json"):
        assert APP_NAME not in (ROOT / "i18n" / name).read_text(encoding="utf-8"), name
    ru = json.loads((ROOT / "i18n" / "ru.json").read_text(encoding="utf-8"))
    assert "{app}" in ru["exit.title"] and "{app}" in ru["memory.label.app"]


def test_menu_order_and_names():
    import json
    nav = (ROOT / "static" / "js" / "nav.js").read_text(encoding="utf-8")
    ids = re.findall(r"\{ id: '(\w+)'", nav)
    assert ids == ["docling", "search", "history", "memory", "models", "settings", "lab"]
    ru = json.loads((ROOT / "i18n" / "ru.json").read_text(encoding="utf-8"))
    assert [ru[f"nav.{i}"] for i in ids[:-1]] == ["Подготовка документов", "Анализ документов", "История", "Память машины",
                                                 "Параметры моделей", "Настройки программы"]
    main = (ROOT / "static" / "js" / "main.js").read_text(encoding="utf-8")
    assert all(re.search(rf"\b{i}: \w+Page", main) for i in ids)
