"""Хранилище индекса: документы, чанки с эмбеддингами (BLOB float32), FTS5 по основам слов (п. 2 и 8.3 ТЗ)."""
from __future__ import annotations

import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from ..core.db import Database
from ..docling.docs import sha256_file
from . import fts
from .chunks import Chunk


@dataclass
class DocState:
    md_path: str
    state: str                       # fresh | missing | changed | params | model | incomplete | unreadable
    doc_id: int | None = None
    n_chunks: int = 0
    chars: int = 0


def vec_to_blob(v: np.ndarray) -> bytes:
    return np.ascontiguousarray(v, dtype=np.float32).tobytes()


def blob_to_vec(b: bytes) -> np.ndarray:
    return np.frombuffer(b, dtype=np.float32)


def normalize_rows(m: np.ndarray) -> np.ndarray:
    n = np.linalg.norm(m, axis=1, keepdims=True)
    n[n == 0] = 1.0
    return (m / n).astype(np.float32)


class IndexStore:
    def __init__(self, db: Database):
        self.db = db

    # --- документы ---------------------------------------------------------------------------
    def doc(self, md_path: str) -> dict[str, Any] | None:
        return self.db.query_one("SELECT * FROM index_docs WHERE md_path=?", (md_path,))

    def doc_by_id(self, doc_id: int) -> dict[str, Any] | None:
        return self.db.query_one("SELECT * FROM index_docs WHERE id=?", (doc_id,))

    def null_embeddings(self, doc_id: int) -> int:
        return int(self.db.query_one("SELECT COUNT(*) AS n FROM chunks WHERE doc_id=? AND emb IS NULL", (doc_id,))["n"])

    def state_of(self, path: Path, chunk_chars: int, overlap: int, emb_model: str | None, doc_prefix: str) -> DocState:
        md = str(path)
        row = self.doc(md)
        if row is None:
            return DocState(md, "missing")
        try:
            st = path.stat()
        except OSError:
            return DocState(md, "unreadable", row["id"])
        if st.st_size != row["size"] or st.st_mtime_ns != row["mtime_ns"]:
            try:
                same = sha256_file(path) == row["sha256"]
            except OSError:
                return DocState(md, "unreadable", row["id"])
            if not same:
                return DocState(md, "changed", row["id"], row["n_chunks"], row["chars"])
            self.db.execute("UPDATE index_docs SET size=?, mtime_ns=? WHERE id=?", (st.st_size, st.st_mtime_ns, row["id"]))
        if row["chunk_chars"] != chunk_chars or row["overlap"] != overlap:
            return DocState(md, "params", row["id"], row["n_chunks"], row["chars"])
        if emb_model:
            if row["emb_model"] != emb_model or (row["doc_prefix"] or "") != (doc_prefix or ""):
                return DocState(md, "model", row["id"], row["n_chunks"], row["chars"])
            if self.null_embeddings(row["id"]):
                return DocState(md, "incomplete", row["id"], row["n_chunks"], row["chars"])
        return DocState(md, "fresh", row["id"], row["n_chunks"], row["chars"])

    def replace_doc(self, path: Path, text: str, sha: str, chunk_chars: int, overlap: int, chunks: list[Chunk]) -> int:
        """Записать документ и его чанки (без эмбеддингов) вместе с FTS-основами; прежние данные документа заменяются."""
        st = path.stat()
        md = str(path)
        with self.db.transaction() as conn:
            old = conn.execute("SELECT id FROM index_docs WHERE md_path=?", (md,)).fetchone()
            if old:
                self._delete_chunks(conn, old["id"])
                conn.execute("DELETE FROM index_docs WHERE id=?", (old["id"],))
            cur = conn.execute(
                "INSERT INTO index_docs(md_path, size, mtime_ns, sha256, chars, chunk_chars, overlap, n_chunks, built_at) VALUES(?,?,?,?,?,?,?,?,?)",
                (md, st.st_size, st.st_mtime_ns, sha, len(text), chunk_chars, overlap, len(chunks), time.time()))
            doc_id = cur.lastrowid
            for c in chunks:
                cc = conn.execute("INSERT INTO chunks(doc_id, idx, start, end, page_lo, page_hi, text) VALUES(?,?,?,?,?,?,?)",
                                  (doc_id, c.idx, c.start, c.end, c.page_lo, c.page_hi, c.text))
                conn.execute("INSERT INTO chunks_fts(rowid, stems) VALUES(?,?)", (cc.lastrowid, fts.index_text(c.text)))
        return doc_id

    @staticmethod
    def _delete_chunks(conn, doc_id: int) -> None:
        conn.execute("DELETE FROM chunks_fts WHERE rowid IN (SELECT id FROM chunks WHERE doc_id=?)", (doc_id,))
        conn.execute("DELETE FROM chunks WHERE doc_id=?", (doc_id,))

    def drop_embeddings(self, doc_id: int) -> None:
        self.db.execute("UPDATE chunks SET emb=NULL WHERE doc_id=?", (doc_id,))
        self.db.execute("UPDATE index_docs SET emb_model=NULL, doc_prefix=NULL, dim=NULL WHERE id=?", (doc_id,))

    def pending(self, doc_id: int, limit: int | None = None) -> list[dict[str, Any]]:
        sql = "SELECT id, idx, text FROM chunks WHERE doc_id=? AND emb IS NULL ORDER BY idx" + (f" LIMIT {int(limit)}" if limit else "")
        return self.db.query(sql, (doc_id,))

    def set_embeddings(self, ids: list[int], vectors: np.ndarray) -> None:
        with self.db.transaction() as conn:
            for i, v in zip(ids, vectors):
                conn.execute("UPDATE chunks SET emb=? WHERE id=?", (vec_to_blob(v), i))

    def begin_embeddings(self, doc_id: int, model: str, doc_prefix: str) -> None:
        """Пометить документ моделью до первой пачки: прерванный посередине документ будет «неполным», а не «другой моделью»."""
        self.db.execute("UPDATE index_docs SET emb_model=?, doc_prefix=? WHERE id=?", (model, doc_prefix or "", doc_id))

    def finish_embeddings(self, doc_id: int, model: str, doc_prefix: str, dim: int) -> None:
        self.db.execute("UPDATE index_docs SET emb_model=?, doc_prefix=?, dim=?, built_at=? WHERE id=?",
                        (model, doc_prefix or "", dim, time.time(), doc_id))

    def delete(self, md_paths: list[str] | None = None) -> int:
        """Удалить индекс документов (None — весь индекс). Возвращает число удалённых документов."""
        with self.db.transaction() as conn:
            rows = conn.execute("SELECT id, md_path FROM index_docs").fetchall()
            wanted = None if md_paths is None else set(md_paths)
            n = 0
            for r in rows:
                if wanted is None or r["md_path"] in wanted:
                    self._delete_chunks(conn, r["id"])
                    conn.execute("DELETE FROM index_docs WHERE id=?", (r["id"],))
                    n += 1
        return n

    def summary(self) -> dict[str, Any]:
        d = self.db.query_one("SELECT COUNT(*) AS docs, COALESCE(SUM(n_chunks),0) AS chunks FROM index_docs")
        models = self.db.query("SELECT emb_model, COUNT(*) AS n FROM index_docs WHERE emb_model IS NOT NULL GROUP BY emb_model")
        return {"docs": d["docs"], "chunks": d["chunks"], "models": {m["emb_model"]: m["n"] for m in models}}

    # --- поиск ---------------------------------------------------------------------------------
    def load_vectors(self, doc_ids: list[int], model: str) -> tuple[np.ndarray, list[int], int]:
        """Матрица нормированных векторов чанков указанных документов (только с этой моделью) и id чанков."""
        ids: list[int] = []
        rows: list[np.ndarray] = []
        dim = 0
        for chunk_start in range(0, len(doc_ids), 200):
            part = doc_ids[chunk_start:chunk_start + 200]
            q = ",".join("?" * len(part))
            for r in self.db.query(
                    f"SELECT c.id AS id, c.emb AS emb FROM chunks c JOIN index_docs d ON d.id=c.doc_id "
                    f"WHERE c.doc_id IN ({q}) AND d.emb_model=? AND c.emb IS NOT NULL", (*part, model)):
                v = blob_to_vec(r["emb"])
                if dim and len(v) != dim:
                    continue                                  # вектор другой размерности — устаревший
                dim = len(v)
                ids.append(r["id"])
                rows.append(v)
        if not rows:
            return np.zeros((0, 0), dtype=np.float32), [], 0
        return np.vstack(rows), ids, dim

    def fts_search(self, match: str, limit: int = 5000) -> list[tuple[int, float]]:
        """(id чанка, bm25) — лучшие первыми. Ошибка синтаксиса запроса → пустой результат."""
        if not match:
            return []
        try:
            rows = self.db.query("SELECT rowid AS id, bm25(chunks_fts) AS score FROM chunks_fts WHERE chunks_fts MATCH ? "
                                 "ORDER BY score LIMIT ?", (match, limit))
        except Exception:                                     # noqa: BLE001 — sqlite3.OperationalError на странном вводе
            return []
        return [(r["id"], r["score"]) for r in rows]

    def chunks(self, ids: list[int]) -> dict[int, dict[str, Any]]:
        out: dict[int, dict[str, Any]] = {}
        for i in range(0, len(ids), 500):
            part = ids[i:i + 500]
            q = ",".join("?" * len(part))
            for r in self.db.query(
                    f"SELECT c.id, c.doc_id, c.idx, c.start, c.end, c.page_lo, c.page_hi, c.text, d.md_path "
                    f"FROM chunks c JOIN index_docs d ON d.id=c.doc_id WHERE c.id IN ({q})", tuple(part)):
                out[r["id"]] = r
        return out

    def neighbor_ids(self, doc_id: int, idx: int, n: int) -> list[int]:
        rows = self.db.query("SELECT id FROM chunks WHERE doc_id=? AND idx BETWEEN ? AND ? AND idx!=? ORDER BY idx",
                             (doc_id, idx - n, idx + n, idx))
        return [r["id"] for r in rows]

    def doc_ids_for(self, md_paths: list[str]) -> dict[str, int]:
        out: dict[str, int] = {}
        for i in range(0, len(md_paths), 500):
            part = md_paths[i:i + 500]
            q = ",".join("?" * len(part))
            for r in self.db.query(f"SELECT id, md_path FROM index_docs WHERE md_path IN ({q})", tuple(part)):
                out[r["md_path"]] = r["id"]
        return out
