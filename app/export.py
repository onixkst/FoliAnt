"""Экспорт результатов поиска: Markdown (как `scan_result.md`) и Excel `.xlsx` (листы «Итог», «Находки», «Предупреждения», «Параметры»)."""
from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any

from .core.db import Database, loads
from .scan import compare as CMP
from .scan.final import format_finding
from .scan.store import ScanStore

LABELS = {
    "ru": {"summary": "Итог", "findings": "Находки", "warnings": "Предупреждения", "params": "Параметры", "metrics": "Метрики", "windows": "Окна",
           "question": "Вопрос", "mode": "Режим", "model": "Модель", "date": "Дата", "duration": "Длительность, с", "state": "Состояние", "answer": "Ответ",
           "doc": "Документ", "pages": "Страницы", "text": "Находка", "cites": "Цитаты ✔/◐/✖", "src": "Источник", "score": "Близость",
           "code": "Код", "level": "Уровень", "details": "Подробности", "key": "Параметр", "value": "Значение", "metric": "Метрика", "side": "Сторона",
           "class": "Класс", "similarity": "Сходство", "runs": "Запуски", "kind": "Тип", "found": "Находок", "no_final": "(нет итогового ответа)", "final_a": "Итог A", "final_b": "Итог B"},
    "en": {"summary": "Summary", "findings": "Findings", "warnings": "Warnings", "params": "Parameters", "metrics": "Metrics", "windows": "Windows",
           "question": "Question", "mode": "Mode", "model": "Model", "date": "Date", "duration": "Duration, s", "state": "State", "answer": "Answer",
           "doc": "Document", "pages": "Pages", "text": "Finding", "cites": "Quotes ✔/◐/✖", "src": "Source", "score": "Similarity",
           "code": "Code", "level": "Level", "details": "Details", "key": "Parameter", "value": "Value", "metric": "Metric", "side": "Side",
           "class": "Class", "similarity": "Similarity", "runs": "Runs", "kind": "Type", "found": "Findings", "no_final": "(no final answer)", "final_a": "Final A", "final_b": "Final B"},
}
_ILLEGAL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def slug(text: str, limit: int = 40) -> str:
    s = re.sub(r"[^\w\-]+", "_", text.strip(), flags=re.UNICODE).strip("_")
    return (s[:limit] or "result")


def _task(db: Database, tid: str) -> dict[str, Any]:
    r = db.query_one("SELECT * FROM tasks WHERE id=?", (tid,))
    if r is None:
        raise KeyError(tid)
    r["params"] = loads(r["params_json"], {})
    r["summary"] = loads(r["summary_json"], {})
    return r


def markdown(db: Database, tid: str) -> str:
    """Markdown результата: заголовок-вопрос, итог, разделитель, находки (формат `scan_result.md` из эталонного скрипта)."""
    t = _task(db, tid)
    question = t["params"].get("question") or t["title"]
    if t["kind"] == CMP.KIND:
        return CMP.export_markdown(db, tid, question)
    st = ScanStore(db)
    res = st.result(tid) or {}
    findings = st.findings(tid)
    joined = "\n\n".join(format_finding(f["doc"], f["where"], f["text"]) for f in findings)
    final = res.get("final_text") or ""
    head = f"# {question}\n\n"
    if not findings and not final:
        return head + "Нигде не найдено.\n"
    return head + (f"{final}\n\n---\n\n" if final else "") + joined + "\n"


def _flatten(prefix: str, obj: Any, out: list[tuple[str, str]]) -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            _flatten(f"{prefix}.{k}" if prefix else str(k), v, out)
    elif isinstance(obj, list) and obj and all(not isinstance(x, (dict, list)) for x in obj):
        out.append((prefix, ", ".join(str(x) for x in obj)))
    else:
        out.append((prefix, json.dumps(obj, ensure_ascii=False) if isinstance(obj, (list, dict)) else str(obj)))


def _clean(v: Any) -> Any:
    return _ILLEGAL.sub("", v) if isinstance(v, str) else v


def _sheet(ws, header: list[str], rows: list[list[Any]], widths: list[int]) -> None:
    from openpyxl.styles import Alignment, Font
    ws.append([_clean(h) for h in header])
    for c in ws[1]:
        c.font = Font(bold=True)
    for r in rows:
        ws.append([_clean(x) for x in r])
    for i, w in enumerate(widths):
        ws.column_dimensions[chr(65 + i)].width = w
    for row in ws.iter_rows(min_row=2):
        for c in row:
            c.alignment = Alignment(wrap_text=True, vertical="top")
    ws.freeze_panes = "A2"


def xlsx(db: Database, tid: str, path: Path, lang: str = "ru") -> Path:
    """Excel: «Итог», «Находки», «Предупреждения», «Параметры» (для сравнения — ещё «Метрики» и «Окна»)."""
    from openpyxl import Workbook
    L = LABELS.get(lang, LABELS["ru"])
    t = _task(db, tid)
    st = ScanStore(db)
    res = st.result(tid) or {}
    wb = Workbook()
    ws = wb.active
    ws.title = L["summary"]
    params = t["params"]
    mode = params.get("mode") or t["kind"]
    rows = [[L["question"], params.get("question") or t["title"]], [L["mode"], mode], [L["model"], res.get("llm") or params.get("llm", "")],
            [L["date"], time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t["started"] or t["created"]))],
            [L["duration"], round(t["duration_s"] or 0, 1)], [L["state"], t["state"]], [L["answer"], res.get("final_text") or L["no_final"]]]
    _sheet(ws, [L["key"], L["value"]], rows, [24, 110])
    if t["kind"] == CMP.KIND:
        rep = CMP.build_report(db, tid)
        m = rep["metrics"]
        ws2 = wb.create_sheet(L["metrics"])
        keys = ["windows", "found", "seconds", "sec_per_window", "tokens_per_s", "final_seconds", "verified_pct", "truncated", "errors"]
        _sheet(ws2, [L["metric"], "A", "B"], [[k, m["A"][k], m["B"][k]] for k in keys] + [[L["model"], m["A"]["model"], m["B"]["model"]]], [24, 26, 26])
        ws3 = wb.create_sheet(L["windows"])
        _sheet(ws3, [L["doc"], L["pages"], L["class"], L["similarity"], "A", "B"],
               [[w["doc"], w["where"], w["cls"], w["similarity"], (w["A"] or {}).get("text", ""), (w["B"] or {}).get("text", "")] for w in rep["windows"]],
               [22, 14, 12, 12, 70, 70])
        ws4 = wb.create_sheet(f"{L['summary']} A-B")
        _sheet(ws4, [L["side"], L["answer"]], [[L["final_a"], m["A"]["final_text"] or L["no_final"]], [L["final_b"], m["B"]["final_text"] or L["no_final"]]], [14, 110])
    else:
        ws2 = wb.create_sheet(L["findings"])
        rows = [[f["doc"], f["where"], f["text"], f"{f['q_ok']}/{f['q_near']}/{f['q_bad']}" if (f["q_ok"] + f["q_near"] + f["q_bad"]) else "",
                 f.get("src", ""), f.get("score"), f.get("model") or ""] for f in st.findings(tid)]
        _sheet(ws2, [L["doc"], L["pages"], L["text"], L["cites"], L["src"], L["score"], L["model"]], rows, [24, 14, 100, 14, 12, 10, 18])
    ws5 = wb.create_sheet(L["warnings"])
    warns = t["summary"].get("warnings", [])
    _sheet(ws5, [L["code"], L["level"], L["details"]], [[w["code"], w["level"], json.dumps(w.get("params") or {}, ensure_ascii=False)] for w in warns], [30, 10, 90])
    ws6 = wb.create_sheet(L["params"])
    flat: list[tuple[str, str]] = []
    _flatten("", {k: v for k, v in params.items() if k != "question"}, flat)
    _sheet(ws6, [L["key"], L["value"]], [[k, v] for k, v in flat], [40, 90])
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return path


def xlsx_many(db: Database, ids: list[str], path: Path, lang: str = "ru") -> Path:
    """Один Excel по нескольким запускам: лист «Запуски» (по строке на запуск) и лист «Находки» (все находки с номером запуска)."""
    from openpyxl import Workbook
    L = LABELS.get(lang, LABELS["ru"])
    st = ScanStore(db)
    wb = Workbook()
    ws = wb.active
    ws.title = L["runs"]
    runs, finds = [], []
    for n, tid in enumerate(ids, 1):
        t = _task(db, tid)
        res = st.result(tid) or {}
        p = t["params"]
        fs = st.findings(tid) if t["kind"].startswith("search.") else []
        runs.append([n, time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t["started"] or t["created"])), t["kind"], p.get("question") or t["title"],
                     p.get("mode") or "", res.get("llm") or p.get("llm", ""), round(t["duration_s"] or 0, 1), t["state"], len(fs),
                     res.get("final_text") or ""])
        finds += [[n, f["doc"], f["where"], f["text"], f"{f['q_ok']}/{f['q_near']}/{f['q_bad']}" if (f["q_ok"] + f["q_near"] + f["q_bad"]) else ""] for f in fs]
    _sheet(ws, ["№", L["date"], L["kind"], L["question"], L["mode"], L["model"], L["duration"], L["state"], L["found"], L["answer"]], runs,
           [5, 20, 16, 50, 10, 22, 14, 14, 10, 90])
    _sheet(wb.create_sheet(L["findings"]), ["№", L["doc"], L["pages"], L["text"], L["cites"]], finds, [5, 24, 14, 100, 14])
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return path


def file_name(db: Database, tid: str, ext: str) -> str:
    t = _task(db, tid)
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(t["started"] or t["created"]))
    return f"{stamp}_{slug(t['params'].get('question') or t['title'])}.{ext}"
