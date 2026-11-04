"""Разбор ответа модели по окну: «ничего не найдено» (п. 8.2, улучшение 6) и извлечение цитат."""
from __future__ import annotations

import re

NONE_MAX_LEN = 40                          # «НЕТ, ...» длиннее этого — уже находка
QUOTE_MIN = 12                             # минимальная длина цитаты (п. 8.7)
_EDGE = re.compile(r"^[\W_]+|[\W_]+$", re.UNICODE)
_QUOTE_CHARS = "«»“”„\"'`"
_QUOTE_PATTERNS = (
    re.compile(r"«([^«»]{%d,}?)»" % QUOTE_MIN),
    re.compile(r"“([^“”]{%d,}?)”" % QUOTE_MIN),
    re.compile(r"„([^„“”]{%d,}?)[“”]" % QUOTE_MIN),
    re.compile(r"\"([^\"\n]{%d,}?)\"" % QUOTE_MIN),
)


def parse_none_words(spec: str | list[str] | None) -> list[str]:
    if isinstance(spec, str):
        spec = [p for p in re.split(r"[,;\n]", spec)]
    words = [w.strip().casefold() for w in (spec or []) if str(w).strip()]
    return words or ["нет"]


def classify(answer: str, none_words: list[str] | None = None) -> str:
    """`none` — в окне ничего нет; `empty` — пустой ответ (например, всё ушло в «размышления»); `found` — находка.

    «НЕТ» распознаётся, если ответ после очистки пробелов и знаков препинания равен слову из списка
    (регистр не важен) либо начинается с него, короче 40 символов, без цифр и цитат.
    """
    words = none_words or ["нет"]
    s = (answer or "").strip()
    if not s:
        return "empty"
    core = _EDGE.sub("", s).casefold()
    if core in words:
        return "none"
    if len(s) < NONE_MAX_LEN and not any(ch.isdigit() for ch in s) and not any(q in s for q in _QUOTE_CHARS):
        if any(core.startswith(w) and (len(core) == len(w) or not core[len(w)].isalnum()) for w in words):
            return "none"
    return "found"


def extract_quotes(answer: str) -> list[str]:
    """Цитаты в «», “”, „“ и "" длиной от 12 символов, в порядке появления, без повторов."""
    found: list[tuple[int, str]] = []
    for rx in _QUOTE_PATTERNS:
        for m in rx.finditer(answer or ""):
            found.append((m.start(), m.group(1).strip()))
    found.sort()
    out: list[str] = []
    for _, q in found:
        if len(q) >= QUOTE_MIN and q not in out:
            out.append(q)
    return out
