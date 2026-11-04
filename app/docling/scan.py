"""Выбор источника и список файлов к обработке (п. 6.3 ТЗ)."""
from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any

from . import naming
from .docs import DocStore, source_state

# Запасной список расширений, если версия Docling ещё не опрошена (читаются из InputFormat установленной версии)
FALLBACK_FORMATS = {"pdf": "pdf", "docx": "docx", "pptx": "pptx", "xlsx": "xlsx", "html": "html", "htm": "html",
                    "md": "md", "csv": "csv", "png": "image", "jpg": "image", "jpeg": "image", "tif": "image",
                    "tiff": "image", "bmp": "image", "webp": "image", "adoc": "asciidoc", "asciidoc": "asciidoc"}
PAGE_COUNT_BUDGET_S = 20.0


def extension_map(input_formats: list[str] | None) -> dict[str, str]:
    """{расширение: формат Docling}. Если версия сообщила форматы — оставляем только их."""
    if not input_formats:
        return dict(FALLBACK_FORMATS)
    allowed = set(input_formats)
    return {ext: fmt for ext, fmt in FALLBACK_FORMATS.items() if fmt in allowed}


def pdf_page_count(path: str) -> int | None:
    """Число страниц PDF без Docling: pypdfium2 из лёгкого окружения программы (None — не удалось)."""
    try:
        import pypdfium2 as pdfium
        pdf = pdfium.PdfDocument(path)
        try:
            return len(pdf)
        finally:
            pdf.close()
    except Exception:  # noqa: BLE001 — повреждённый/зашифрованный PDF не должен ронять просмотр папки
        return None


def scan(path: str, *, recursive: bool, extensions: dict[str, str], output_dir: Path, template: str,
         store: DocStore, count_pages: bool = True, root_override: str | None = None) -> dict[str, Any]:
    """Список файлов. `path` — файл или папка. Имя результата считается относительно папки (для файла — просто имя)."""
    p = Path(path)
    if not p.exists():
        return {"files": [], "root": None, "error": "not_found"}
    if p.is_dir():
        root = str(p)
        it = p.rglob("*") if recursive else p.glob("*")
        found = sorted(x for x in it if x.is_file() and x.suffix.lower().lstrip(".") in extensions)
    else:
        root = root_override
        found = [p] if p.suffix.lower().lstrip(".") in extensions else []
        if not found:
            return {"files": [], "root": root, "error": "unsupported_format"}
    stems = naming.unique_names([(str(f), naming.output_stem(str(f), root, template)) for f in found])
    deadline = time.monotonic() + PAGE_COUNT_BUDGET_S
    files: list[dict[str, Any]] = []
    for f in found:
        ext = f.suffix.lower().lstrip(".")
        try:
            st = f.stat()
        except OSError:
            continue
        md = output_dir / f"{stems[str(f)]}.md"
        doc = store.by_md(str(md))
        md_exists = md.exists()
        pages = None
        if ext == "pdf" and count_pages and time.monotonic() < deadline:
            pages = pdf_page_count(str(f))
        files.append({
            "path": str(f), "name": f.name, "rel": os.path.relpath(f, root) if root else f.name,
            "format": extensions[ext], "ext": ext, "size": st.st_size, "pages": pages,
            "md": str(md), "md_exists": md_exists,
            "state": source_state(doc, str(f), md_exists, md_mtime=md.stat().st_mtime if md_exists else None),
            "selected": True,
        })
    return {"files": files, "root": root, "error": None}


def summarize(files: list[dict[str, Any]], *, skip_existing: bool, pages_per_min: float | None) -> dict[str, Any]:
    """Итог по выбранным файлам: сколько будет обработано, страниц, оценка времени (по истории скорости)."""
    todo = [f for f in files if f.get("selected", True) and not (skip_existing and f["state"] in ("done", "md_newer"))]
    pages = sum((f["pages"] or 1) for f in todo)
    eta = pages / pages_per_min * 60 if pages_per_min and pages_per_min > 0 else None
    return {"selected": sum(1 for f in files if f.get("selected", True)), "to_process": len(todo), "skipped": sum(
        1 for f in files if f.get("selected", True)) - len(todo), "pages": pages,
        "unknown_pages": sum(1 for f in todo if f["ext"] == "pdf" and f["pages"] is None), "eta_seconds": eta}
