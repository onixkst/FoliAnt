"""Хранение результатов полного скана в SQLite: план окон, статус окон, находки, итог."""
from __future__ import annotations

import time
from typing import Any

from ..core.db import Database, dumps, loads

DONE_STATES = ("ok", "none", "empty", "skipped", "split")      # окна, которые при продолжении повторять не нужно


class ScanStore:
    def __init__(self, db: Database):
        self.db = db

    # --- план ------------------------------------------------------------------
    def save_doc(self, task_id: str, doc_idx: int, md_path: str, name: str, chars: int, cpt: float,
                 win_chars: int, windows: int) -> None:
        self.db.execute(
            "INSERT INTO scan_docs(task_id, doc_idx, md_path, name, chars, cpt, win_chars, windows) VALUES(?,?,?,?,?,?,?,?) "
            "ON CONFLICT(task_id, doc_idx) DO UPDATE SET md_path=excluded.md_path, name=excluded.name, chars=excluded.chars,"
            " cpt=excluded.cpt, win_chars=excluded.win_chars, windows=excluded.windows",
            (task_id, doc_idx, md_path, name, chars, cpt, win_chars, windows))

    def docs(self, task_id: str) -> list[dict[str, Any]]:
        return self.db.query("SELECT * FROM scan_docs WHERE task_id=? ORDER BY doc_idx", (task_id,))

    def reset_doc(self, task_id: str, doc_idx: int) -> None:
        for table in ("scan_windows", "findings"):
            self.db.execute(f"DELETE FROM {table} WHERE task_id=? AND doc_idx=?", (task_id, doc_idx))

    # --- окна ------------------------------------------------------------------
    def windows(self, task_id: str, doc_idx: int | None = None) -> list[dict[str, Any]]:
        if doc_idx is None:
            return self.db.query("SELECT * FROM scan_windows WHERE task_id=? ORDER BY doc_idx, idx, sub", (task_id,))
        return self.db.query("SELECT * FROM scan_windows WHERE task_id=? AND doc_idx=? ORDER BY idx, sub", (task_id, doc_idx))

    def done_windows(self, task_id: str, doc_idx: int) -> set[tuple[int, int]]:
        rows = self.db.query(
            f"SELECT idx, sub FROM scan_windows WHERE task_id=? AND doc_idx=? AND status IN ({','.join('?' * len(DONE_STATES))})",
            (task_id, doc_idx, *DONE_STATES))
        return {(r["idx"], r["sub"]) for r in rows}

    def save_window(self, task_id: str, doc_idx: int, idx: int, sub: int, start: int, end: int, status: str, *,
                    prompt_tokens: int | None = None, eval_tokens: int | None = None, seconds: float | None = None,
                    truncated: bool = False, error: str | None = None, finding: dict[str, Any] | None = None) -> int | None:
        """Записать окно и (если есть) находку одной транзакцией. Возвращает id находки."""
        fid = None
        with self.db.transaction() as conn:
            conn.execute("DELETE FROM findings WHERE task_id=? AND doc_idx=? AND idx=? AND sub=?", (task_id, doc_idx, idx, sub))
            conn.execute(
                "INSERT OR REPLACE INTO scan_windows(task_id, doc_idx, idx, sub, start, end, status, prompt_tokens, eval_tokens,"
                " seconds, truncated, error) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                (task_id, doc_idx, idx, sub, start, end, status, prompt_tokens, eval_tokens, seconds, int(truncated), error))
            if finding is not None:
                cur = conn.execute(
                    "INSERT INTO findings(task_id, doc_idx, idx, sub, doc, md_path, page_lo, page_hi, where_txt, text, quotes_json,"
                    " q_ok, q_near, q_bad, model, created) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (task_id, doc_idx, idx, sub, finding["doc"], finding["md_path"], finding.get("page_lo"), finding.get("page_hi"),
                     finding.get("where", ""), finding["text"], dumps(finding.get("quotes", [])), finding.get("q_ok", 0),
                     finding.get("q_near", 0), finding.get("q_bad", 0), finding.get("model"), time.time()))
                fid = cur.lastrowid
        return fid

    def add_finding(self, task_id: str, doc_idx: int, idx: int, doc: str, md_path: str, page_lo: int | None, page_hi: int | None,
                    where: str, text: str, model: str | None, extra: dict[str, Any]) -> int:
        cur = self.db.execute(
            "INSERT INTO findings(task_id, doc_idx, idx, sub, doc, md_path, page_lo, page_hi, where_txt, text, model, created, extra_json) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (task_id, doc_idx, idx, 0, doc, md_path, page_lo, page_hi, where, text, model, time.time(), dumps(extra)))
        return int(cur.lastrowid)

    # --- находки ---------------------------------------------------------------
    @staticmethod
    def _finding(r: dict[str, Any]) -> dict[str, Any]:
        r = dict(r)
        r["quotes"] = loads(r.pop("quotes_json"), [])
        r["where"] = r.pop("where_txt")
        r.update(loads(r.pop("extra_json", None), {}))
        return r

    def findings(self, task_id: str, *, offset: int = 0, limit: int = 100000) -> list[dict[str, Any]]:
        rows = self.db.query("SELECT * FROM findings WHERE task_id=? ORDER BY doc_idx, idx, sub LIMIT ? OFFSET ?",
                             (task_id, limit, offset))
        return [self._finding(r) for r in rows]

    def set_user_ok(self, finding_id: int, ok: bool) -> dict[str, Any] | None:
        """Пометка пользователя «цитата верна» (ложное ✖): хранится в `extra_json` находки."""
        row = self.db.query_one("SELECT * FROM findings WHERE id=?", (finding_id,))
        if row is None:
            return None
        extra = loads(row["extra_json"], {})
        if ok:
            extra["user_ok"] = True
        else:
            extra.pop("user_ok", None)
        self.db.execute("UPDATE findings SET extra_json=? WHERE id=?", (dumps(extra), finding_id))
        return self._finding(self.db.query_one("SELECT * FROM findings WHERE id=?", (finding_id,)))

    def quote_stats(self) -> list[dict[str, Any]]:
        """По моделям: сколько находок получили ✖ и у скольких из них пользователь отметил «цитата верна» (ложные ✖)."""
        out: dict[str, dict[str, Any]] = {}
        for r in self.db.query("SELECT model, extra_json FROM findings WHERE q_bad > 0"):
            m = out.setdefault(r["model"] or "", {"model": r["model"] or "", "flagged": 0, "false_flags": 0})
            m["flagged"] += 1
            m["false_flags"] += 1 if loads(r["extra_json"], {}).get("user_ok") else 0
        for m in out.values():
            m["false_pct"] = round(100 * m["false_flags"] / m["flagged"])
        return sorted(out.values(), key=lambda m: -m["flagged"])

    def has_findings(self, task_id: str, doc_idx: int) -> bool:
        return self.db.query_one("SELECT 1 AS x FROM findings WHERE task_id=? AND doc_idx=? LIMIT 1", (task_id, doc_idx)) is not None

    def count_findings(self, task_id: str) -> int:
        return int(self.db.query_one("SELECT COUNT(*) AS n FROM findings WHERE task_id=?", (task_id,))["n"])

    # --- итог ------------------------------------------------------------------
    def save_result(self, task_id: str, question: str, mode: str, llm: str, final_text: str, final: dict[str, Any],
                    stat: dict[str, Any]) -> None:
        self.db.execute(
            "INSERT INTO scan_results(task_id, question, mode, llm, final_text, final_json, stat_json, created) VALUES(?,?,?,?,?,?,?,?) "
            "ON CONFLICT(task_id) DO UPDATE SET question=excluded.question, mode=excluded.mode, llm=excluded.llm,"
            " final_text=excluded.final_text, final_json=excluded.final_json, stat_json=excluded.stat_json",
            (task_id, question, mode, llm, final_text, dumps(final), dumps(stat), time.time()))

    def result(self, task_id: str) -> dict[str, Any] | None:
        r = self.db.query_one("SELECT * FROM scan_results WHERE task_id=?", (task_id,))
        if r is None:
            return None
        r["final"] = loads(r.pop("final_json"), {})
        r["stat"] = loads(r.pop("stat_json"), {})
        return r

    def recent_rate(self, llm: str, num_ctx: int | None = None, parallel: int = 1, limit: int = 5) -> float | None:
        """Средняя длительность вызова модели на одно окно (с) по последним запускам этой модели."""
        rows = self.db.query("SELECT stat_json FROM scan_results WHERE llm=? ORDER BY created DESC LIMIT 30", (llm,))
        vals = []
        for r in rows:
            st = loads(r["stat_json"], {})
            if st.get("sec_per_window") and st.get("parallel", 1) == parallel and (num_ctx is None or st.get("num_ctx") == num_ctx):
                vals.append(float(st["sec_per_window"]))
            if len(vals) >= limit:
                break
        return sum(vals) / len(vals) if vals else None

    # --- копирование для повторов ---------------------------------------------
    def clone(self, src: str, dst: str, redo: set[tuple[int, int, int]], *, split: bool = False) -> None:
        """Копирует результаты прежнего запуска, кроме окон из `redo` (они будут посчитаны заново).

        split=True: окна из `redo` остаются в копии со статусом `split` (их заменяют более мелкие подокна).
        """
        with self.db.transaction() as conn:
            conn.execute("INSERT OR IGNORE INTO scan_docs SELECT ?, doc_idx, md_path, name, chars, cpt, win_chars, windows "
                         "FROM scan_docs WHERE task_id=?", (dst, src))
            for w in conn.execute("SELECT * FROM scan_windows WHERE task_id=?", (src,)).fetchall():
                key = (w["doc_idx"], w["idx"], w["sub"])
                if key in redo:
                    if split:
                        conn.execute(
                            "INSERT OR REPLACE INTO scan_windows(task_id, doc_idx, idx, sub, start, end, status, prompt_tokens,"
                            " eval_tokens, seconds, truncated, error) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                            (dst, w["doc_idx"], w["idx"], w["sub"], w["start"], w["end"], "split", w["prompt_tokens"],
                             w["eval_tokens"], w["seconds"], w["truncated"], None))
                    continue
                conn.execute(
                    "INSERT OR REPLACE INTO scan_windows(task_id, doc_idx, idx, sub, start, end, status, prompt_tokens,"
                    " eval_tokens, seconds, truncated, error) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                    (dst, w["doc_idx"], w["idx"], w["sub"], w["start"], w["end"], w["status"], w["prompt_tokens"],
                     w["eval_tokens"], w["seconds"], w["truncated"], w["error"]))
            for f in conn.execute("SELECT * FROM findings WHERE task_id=? ORDER BY id", (src,)).fetchall():
                if (f["doc_idx"], f["idx"], f["sub"]) in redo:
                    continue
                conn.execute(
                    "INSERT INTO findings(task_id, doc_idx, idx, sub, doc, md_path, page_lo, page_hi, where_txt, text, quotes_json,"
                    " q_ok, q_near, q_bad, model, created) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (dst, f["doc_idx"], f["idx"], f["sub"], f["doc"], f["md_path"], f["page_lo"], f["page_hi"], f["where_txt"],
                     f["text"], f["quotes_json"], f["q_ok"], f["q_near"], f["q_bad"], f["model"], f["created"]))

    def windows_with(self, task_id: str, *, truncated: bool = False, status: str | None = None) -> list[tuple[int, int, int]]:
        sql = "SELECT doc_idx, idx, sub FROM scan_windows WHERE task_id=?"
        args: list[Any] = [task_id]
        if truncated:
            sql += " AND truncated=1 AND status!='split'"
        if status:
            sql += " AND status=?"
            args.append(status)
        return [(r["doc_idx"], r["idx"], r["sub"]) for r in self.db.query(sql + " ORDER BY doc_idx, idx, sub", tuple(args))]
