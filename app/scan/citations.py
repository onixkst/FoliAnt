"""Проверка цитат (п. 8.7 ТЗ): подтверждена / почти / не найдена.

Нормализация: регистр, ё→е, пробелы и переводы строк, мягкие переносы, дефисные переносы строк, markdown-символы
(Docling экранирует `_` как `\\_`; модель цитирует без экранирования — обе стороны нормализуются одинаково).
"""
from __future__ import annotations

import re
from difflib import SequenceMatcher

from .answers import extract_quotes

try:                                    # необязательная быстрая библиотека
    from rapidfuzz import fuzz as _fuzz
except Exception:                       # noqa: BLE001
    _fuzz = None

OK, NEAR, BAD = "ok", "near", "bad"
_ORDER = {OK: 2, NEAR: 1, BAD: 0}
_SOFT_HYPHEN = "­"
_HYPHEN_BREAK = re.compile(r"(\w)[-‐‑]\s*\n\s*(\w)")
_MD_CHARS = re.compile(r"[\\*_#`|>~\[\]]")
_SPACES = re.compile(r"\s+")
_ELLIPSIS = re.compile(r"…|\.{3,}")
_QUOTES = str.maketrans({c: " " for c in "«»“”„\"'"})
MIN_SEGMENT = 8


def normalize(text: str) -> str:
    s = (text or "").replace(_SOFT_HYPHEN, "")
    s = _HYPHEN_BREAK.sub(r"\1\2", s)
    s = s.casefold().replace("ё", "е").replace(" ", " ")
    s = _MD_CHARS.sub("", s)
    s = s.translate(_QUOTES)
    return _SPACES.sub(" ", s).strip()


def _best_ratio(needle: str, hay: str) -> float:
    if not needle or not hay:
        return 0.0
    if _fuzz is not None:
        return _fuzz.partial_ratio(needle, hay) / 100.0
    L = len(needle)
    if L >= len(hay):
        return SequenceMatcher(None, needle, hay, autojunk=False).ratio()
    span = int(L * 1.15) + 2
    step = max(1, L // 4)
    best = 0.0
    sm = SequenceMatcher(None, autojunk=False)
    sm.set_seq2(needle)
    for i in range(0, len(hay) - L + step, step):
        sm.set_seq1(hay[i:i + span])
        if sm.real_quick_ratio() < best or sm.quick_ratio() < max(best, 0.6):
            continue
        best = max(best, sm.ratio())
        if best >= 0.999:
            break
    return best


def check_quote(quote: str, window_norm: str, threshold: float = 0.90) -> tuple[str, float]:
    """(статус, оценка 0..1). Цитата с многоточием проверяется по частям; итог — по худшей."""
    parts = [normalize(p) for p in _ELLIPSIS.split(quote)]
    parts = [p for p in parts if len(p) >= MIN_SEGMENT] or [normalize(quote)]
    worst: tuple[str, float] | None = None
    for p in parts:
        if not p:
            continue
        if p in window_norm:
            res = (OK, 1.0)
        else:
            r = _best_ratio(p, window_norm)
            res = (NEAR, r) if r >= threshold else (BAD, r)
        if worst is None or _ORDER[res[0]] < _ORDER[worst[0]] or (res[0] == worst[0] and res[1] < worst[1]):
            worst = res
    return worst or (BAD, 0.0)


def check_answer(answer: str, window_text: str, threshold: float = 0.90) -> list[dict]:
    quotes = extract_quotes(answer)
    if not quotes:
        return []
    wn = normalize(window_text)
    out = []
    for q in quotes:
        status, score = check_quote(q, wn, threshold)
        out.append({"text": q, "status": status, "score": round(score, 3)})
    return out


def summarize(statuses: list[dict]) -> dict[str, int]:
    return {OK: sum(1 for s in statuses if s["status"] == OK), NEAR: sum(1 for s in statuses if s["status"] == NEAR),
            BAD: sum(1 for s in statuses if s["status"] == BAD)}
