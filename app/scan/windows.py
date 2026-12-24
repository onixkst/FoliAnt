"""Нарезка документа на окна и определение страниц окна — порт `windows()` и `make_pager()` из reference/scan_all.py.

Поведение для размера в символах полностью совпадает со скриптом (проверяется тестом на эквивалентность).
"""
from __future__ import annotations

import bisect
import re
from collections.abc import Callable, Iterator

PAGE_RE = re.compile(r"\[Стр\. (\d+)\]")
CHARS_PER_TOKEN_DEFAULT = 3.0


def windows(text: str, window: int, overlap: int) -> Iterator[tuple[int, int]]:
    i, n = 0, len(text)
    while i < n:
        j = min(i + window, n)
        if j < n:
            k = text.rfind("\n", i, j)
            j = k if k > i + window // 2 else j
        yield i, j
        if j >= n:
            break
        i = max(j - overlap, i + 1)


def make_pager(text: str) -> Callable[[int, int], str]:
    """`pages(s, e)` → «стр. 5» / «стр. 5-6» / «» (если в тексте нет маркеров)."""
    marks = [(m.start(), int(m.group(1))) for m in PAGE_RE.finditer(text)]
    pos = [p for p, _ in marks]

    def pages(s: int, e: int) -> str:
        lo, hi = page_range(marks, pos, s, e)
        if lo is None:
            return ""
        return f"стр. {lo}" if lo == hi else f"стр. {lo}-{hi}"
    return pages


def page_range(marks: list[tuple[int, int]], pos: list[int], s: int, e: int) -> tuple[int | None, int | None]:
    if not marks:
        return None, None
    i = bisect.bisect_right(pos, s)
    j = bisect.bisect_left(pos, e)
    lo = marks[i - 1][1] if i else marks[0][1]
    hi = max(marks[j - 1][1], lo) if j else lo
    return lo, hi


def page_bounds(text: str):
    """Функция `(s, e) → (lo, hi)` с числами страниц (для хранения в БД и ссылок)."""
    marks = [(m.start(), int(m.group(1))) for m in PAGE_RE.finditer(text)]
    pos = [p for p, _ in marks]
    return lambda s, e: page_range(marks, pos, s, e)


def window_chars(size: int, unit: str, chars_per_token: float) -> int:
    """Размер окна в символах: для токенов — по (откалиброванному) отношению символ/токен."""
    if unit == "tokens":
        return max(200, int(size * max(chars_per_token, 0.5)))
    return max(200, int(size))


def plan(text: str, size: int, unit: str, overlap: int, chars_per_token: float) -> list[tuple[int, int]]:
    """Окна документа. Перекрытие, заданное в токенах, пересчитывается так же, как размер."""
    win = window_chars(size, unit, chars_per_token)
    ov = int(overlap * chars_per_token) if unit == "tokens" else int(overlap)
    ov = max(0, min(ov, win - 1))
    return list(windows(text, win, ov))
