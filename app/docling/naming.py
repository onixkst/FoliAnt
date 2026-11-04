"""Имена выходных файлов (п. 6.2 ТЗ): `папка/подпапка/файл.pdf` → `папка__подпапка__файл.md`, как в convert_folder.py."""
from __future__ import annotations

import re
from pathlib import PurePath, PurePosixPath, PureWindowsPath

DEFAULT_TEMPLATE = "{path}"
SEP = "__"
_BAD = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}
MAX_NAME = 180        # запас до лимита пути Windows (260) с учётом папки вывода
TEMPLATE_FIELDS = {"path", "stem", "ext", "parent", "root"}


def _pure(path: str, windows: bool | None) -> PurePath:
    if windows is None:
        windows = "\\" in path or bool(re.match(r"^[A-Za-z]:", path))
    return PureWindowsPath(path) if windows else PurePosixPath(path)


def sanitize(name: str) -> str:
    """Убрать символы, недопустимые в именах Windows; зарезервированные имена получают суффикс."""
    out = _BAD.sub("_", name).strip(" .")
    if out.lower() in RESERVED:
        out += "_"
    return out or "_"


def relative_parts(src: str, root: str | None, *, windows: bool | None = None) -> tuple[str, ...]:
    """Части пути относительно корня (без расширения у последней). Без корня — только имя файла (как для одного файла в скрипте)."""
    sp = _pure(src, windows)
    if root:
        try:
            rel = sp.relative_to(_pure(root, windows))
        except ValueError:
            rel = PurePosixPath(sp.name)
    else:
        rel = PurePosixPath(sp.name)
    parts = list(rel.parts)
    parts[-1] = PurePosixPath(parts[-1]).stem if "." in parts[-1] else parts[-1]
    return tuple(parts)


def output_stem(src: str, root: str | None, template: str = DEFAULT_TEMPLATE, *, windows: bool | None = None) -> str:
    """Имя выходного файла без расширения по шаблону: {path} (части через `__`), {stem}, {ext}, {parent}, {root}."""
    parts = relative_parts(src, root, windows=windows)
    sp = _pure(src, windows)
    values = {"path": SEP.join(parts), "stem": parts[-1], "ext": sp.suffix.lstrip(".").lower(),
              "parent": parts[-2] if len(parts) > 1 else "", "root": _pure(root, windows).name if root else ""}
    name = template.format(**values)
    name = sanitize(name)
    if len(name) > MAX_NAME:               # слишком длинный путь: обрезаем с сохранением конца и хвоста-хеша
        import hashlib
        h = hashlib.sha1(name.encode("utf-8")).hexdigest()[:8]
        name = name[: MAX_NAME - 9] + "~" + h
    return name


def validate_template(template: str) -> str | None:
    """None — шаблон корректен; иначе код ошибки."""
    if not template.strip():
        return "empty"
    try:
        fields = {f for _, f, _, _ in __import__("string").Formatter().parse(template) if f}
    except ValueError:
        return "syntax"
    if not fields <= TEMPLATE_FIELDS:
        return "unknown_field"
    return None


def unique_names(items: list[tuple[str, str]]) -> dict[str, str]:
    """Развести коллизии: {src: stem}. Если у двух файлов одно имя (например, a.pdf и a.docx), добавляется `.ext`."""
    count: dict[str, int] = {}
    for _, stem in items:
        count[stem.lower()] = count.get(stem.lower(), 0) + 1
    out: dict[str, str] = {}
    for src, stem in items:
        if count[stem.lower()] > 1:
            ext = _pure(src, None).suffix.lstrip(".").lower()
            stem = f"{stem}.{ext}" if ext else stem
        out[src] = stem
    return out
