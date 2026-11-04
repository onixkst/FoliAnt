"""Таблица `docs`: связь .md ↔ исходник, настройки конвертации, отчёт качества (п. 6.7 ТЗ)."""
from __future__ import annotations

import hashlib
import os
import time
from pathlib import Path
from typing import Any

from ..core.db import Database, dumps, loads
from . import naming

READ_BLOCK = 1024 * 1024


def sha256_file(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(READ_BLOCK), b""):
            h.update(block)
    return h.hexdigest()


def _row(r: dict[str, Any]) -> dict[str, Any]:
    r = dict(r)
    r["settings"] = loads(r.pop("docling_settings_json"), {})
    r["quality"] = loads(r.pop("quality_json"), {})
    r["paginated"] = bool(r["paginated"])
    return r


class DocStore:
    def __init__(self, db: Database):
        self.db = db

    def upsert(self, md_path: str, *, src_path: str | None, sha256: str | None, src_size: int | None,
               src_mtime: float | None, pages: int | None, paginated: bool, settings: dict[str, Any],
               quality: dict[str, Any]) -> int:
        self.db.execute(
            "INSERT INTO docs(md_path, src_path, sha256, src_size, src_mtime, pages, paginated, converted_at,"
            " docling_settings_json, quality_json) VALUES(?,?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(md_path) DO UPDATE SET src_path=excluded.src_path, sha256=excluded.sha256, "
            "src_size=excluded.src_size, src_mtime=excluded.src_mtime, pages=excluded.pages, "
            "paginated=excluded.paginated, converted_at=excluded.converted_at, "
            "docling_settings_json=excluded.docling_settings_json, quality_json=excluded.quality_json",
            (md_path, src_path, sha256, src_size, src_mtime, pages, int(paginated), time.time(), dumps(settings), dumps(quality)))
        return self.db.query_one("SELECT id FROM docs WHERE md_path=?", (md_path,))["id"]

    def get(self, doc_id: int) -> dict[str, Any] | None:
        r = self.db.query_one("SELECT * FROM docs WHERE id=?", (doc_id,))
        return _row(r) if r else None

    def by_md(self, md_path: str) -> dict[str, Any] | None:
        r = self.db.query_one("SELECT * FROM docs WHERE md_path=?", (md_path,))
        return _row(r) if r else None

    def by_src(self, src_path: str) -> dict[str, Any] | None:
        r = self.db.query_one("SELECT * FROM docs WHERE src_path=? ORDER BY converted_at DESC", (src_path,))
        return _row(r) if r else None

    def list(self, limit: int = 500, offset: int = 0, q: str | None = None) -> list[dict[str, Any]]:
        sql, args = "SELECT * FROM docs", []
        if q:
            sql += " WHERE md_path LIKE ? OR src_path LIKE ?"
            args += [f"%{q}%", f"%{q}%"]
        sql += " ORDER BY converted_at DESC, id DESC LIMIT ? OFFSET ?"
        return [_row(r) for r in self.db.query(sql, tuple(args + [limit, offset]))]

    def update_quality(self, doc_id: int, quality: dict[str, Any], pages: int | None = None) -> None:
        if pages is None:
            self.db.execute("UPDATE docs SET quality_json=? WHERE id=?", (dumps(quality), doc_id))
        else:
            self.db.execute("UPDATE docs SET quality_json=?, pages=? WHERE id=?", (dumps(quality), pages, doc_id))

    def set_source(self, doc_id: int, src_path: str) -> None:
        st = os.stat(src_path)
        self.db.execute("UPDATE docs SET src_path=?, sha256=?, src_size=?, src_mtime=? WHERE id=?",
                        (src_path, sha256_file(src_path), st.st_size, st.st_mtime, doc_id))

    def delete(self, doc_id: int) -> None:
        self.db.execute("DELETE FROM docs WHERE id=?", (doc_id,))


def source_state(doc: dict[str, Any] | None, src_path: str, md_exists: bool, *, md_mtime: float | None = None) -> str:
    """Состояние файла в списке к обработке (п. 6.3 ТЗ):

    new — .md ещё нет; done — готов (будет пропущен); changed — исходник изменился после конвертации;
    md_newer — .md правили вручную после конвертации (исходник не менялся).
    """
    if not md_exists:
        return "new"
    try:
        st = os.stat(src_path)
    except OSError:
        return "done"
    if doc and doc.get("src_size") is not None:
        if st.st_size != doc["src_size"] or (doc.get("src_mtime") and abs(st.st_mtime - doc["src_mtime"]) > 2):
            # размер/время изменились: уточняем по хешу, чтобы простая перезапись даты не считалась изменением
            if doc.get("sha256") and sha256_file(src_path) == doc["sha256"]:
                return "done"
            return "changed"
        if md_mtime and doc.get("converted_at") and md_mtime > doc["converted_at"] + 2:
            return "md_newer"
        return "done"
    # .md без записи (сделан скриптом): сравниваем только даты
    if md_mtime is not None and md_mtime < st.st_mtime - 2:
        return "changed"
    return "done"


# --- Привязка .md, созданных скриптом, к исходникам (п. 6.7) ---------------------------
def bind_legacy(store: DocStore, md_dir: Path, src_root: Path, *, template: str = naming.DEFAULT_TEMPLATE,
                extensions: set[str] | None = None) -> dict[str, Any]:
    """Сопоставить .md без записей с файлами из `src_root` обратным способом: считаем имя для каждого исходника
    по тем же правилам и сравниваем с именем .md (так не нужно угадывать, где в имени был разделитель `__`)."""
    exts = {e.lower().lstrip(".") for e in (extensions or {"pdf", "docx", "pptx", "xlsx", "html", "htm", "png", "jpg", "jpeg", "tif", "tiff", "bmp", "md", "csv"})}
    by_stem: dict[str, list[Path]] = {}
    for p in sorted(src_root.rglob("*")):
        if p.is_file() and p.suffix.lower().lstrip(".") in exts:
            by_stem.setdefault(naming.output_stem(str(p), str(src_root), template).lower(), []).append(p)
    bound, ambiguous, missing, known = [], [], [], 0
    for md in sorted(md_dir.glob("*.md")):
        if store.by_md(str(md)):
            known += 1
            continue
        cands = by_stem.get(md.stem.lower(), [])
        if len(cands) == 1:
            src = cands[0]
            st = os.stat(src)
            from .quality import analyze_markdown
            text = md.read_text(encoding="utf-8", errors="replace")
            q = analyze_markdown(text)
            store.upsert(str(md), src_path=str(src), sha256=sha256_file(src), src_size=st.st_size, src_mtime=st.st_mtime,
                         pages=q["total_pages"] or None, paginated=bool(q["total_pages"]), settings={"legacy": True}, quality=q)
            bound.append({"md": md.name, "src": str(src)})
        elif len(cands) > 1:
            ambiguous.append({"md": md.name, "candidates": [str(c) for c in cands]})
        else:
            missing.append(md.name)
    return {"bound": bound, "ambiguous": ambiguous, "missing": missing, "already_known": known}
