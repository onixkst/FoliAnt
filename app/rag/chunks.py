"""Нарезка документа на чанки с номерами страниц (п. 8.3 ТЗ): та же нарезка по символам, что у окон скана."""
from __future__ import annotations

import re
from dataclasses import dataclass

from ..scan import windows as W

_MARKER_LINE = re.compile(r"^[ \t]*\[Стр\. \d+\][ \t]*\n?", re.M)


@dataclass
class Chunk:
    idx: int
    start: int
    end: int
    page_lo: int | None
    page_hi: int | None
    text: str


def strip_markers(text: str) -> str:
    """Убрать маркеры страниц и лишние пустые строки: для эмбеддингов и показа они только мешают."""
    t = _MARKER_LINE.sub("", text)
    return re.sub(r"\n{3,}", "\n\n", t).strip()


def make_chunks(text: str, size: int, overlap: int) -> list[Chunk]:
    bounds = W.page_bounds(text)
    out: list[Chunk] = []
    for s, e in W.windows(text, size, overlap):
        body = strip_markers(text[s:e])
        if len(body) < 3:
            continue
        lo, hi = bounds(s, e)
        out.append(Chunk(len(out), s, e, lo, hi, body))
    return out
