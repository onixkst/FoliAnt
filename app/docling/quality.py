"""Проверка качества конвертации (п. 6.6 ТЗ): страницы без текста, почти пустые, малотекстовые, «мусорные» символы."""
from __future__ import annotations

import re
import statistics
from typing import Any

PAGE_RE = re.compile(r"\[Стр\. (\d+)\]")
DEFAULT_MIN_CHARS = 30          # «почти пустая» — меньше этого числа символов
DEFAULT_MEDIAN_RATIO = 0.2      # «намного меньше медианы» — меньше 20 % медианы
GARBAGE_WARN = 0.02             # доля «мусора» на странице, с которой она подозрительна
GARBAGE_DOC_WARN = 0.01
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")
_PRIVATE = re.compile(r"[-]")


def garbage_ratio(text: str) -> float:
    """Доля символов «мусора»: � (U+FFFD), управляющие, символы из области частного использования."""
    if not text:
        return 0.0
    bad = text.count("�") + len(_CONTROL.findall(text)) + len(_PRIVATE.findall(text))
    return bad / len(text)


def analyze(chars_by_page: dict[int, int], garbage_by_page: dict[int, float] | None = None, *,
            min_chars: int = DEFAULT_MIN_CHARS, median_ratio: float = DEFAULT_MEDIAN_RATIO,
            ok_pages: set[int] | None = None) -> dict[str, Any]:
    """Отчёт по страницам. `ok_pages` — страницы, помеченные пользователем как нормальные (пустые на самом деле)."""
    garbage_by_page = garbage_by_page or {}
    ok_pages = ok_pages or set()
    pages = sorted(chars_by_page)
    non_empty = [chars_by_page[p] for p in pages if chars_by_page[p] > 0]
    median = statistics.median(non_empty) if non_empty else 0
    out_pages: list[dict[str, Any]] = []
    for p in pages:
        n = chars_by_page[p]
        flags: list[str] = []
        if n == 0:
            flags.append("empty")
        elif n < min_chars:
            flags.append("near_empty")
        elif median and n < median * median_ratio:
            flags.append("below_median")
        if garbage_by_page.get(p, 0.0) >= GARBAGE_WARN:
            flags.append("garbage")
        marked_ok = p in ok_pages
        out_pages.append({"page": p, "chars": n, "flags": flags, "ok": marked_ok,
                          "garbage": round(garbage_by_page.get(p, 0.0), 4)})
    suspicious = [x["page"] for x in out_pages if x["flags"] and not x["ok"]]
    total_chars = sum(chars_by_page.values()) or 1
    doc_garbage = sum(garbage_by_page.get(p, 0.0) * chars_by_page[p] for p in pages) / total_chars
    empty = [p for p in suspicious if chars_by_page[p] == 0]
    share = len(suspicious) / len(pages) if pages else 0.0
    if not pages:
        level = "red"
    elif empty and share > 0.3 or share > 0.3 or doc_garbage >= GARBAGE_DOC_WARN * 3:
        level = "red"
    elif suspicious or doc_garbage >= GARBAGE_DOC_WARN:
        level = "yellow"
    else:
        level = "green"
    return {"level": level, "pages": out_pages, "suspicious": suspicious, "empty": empty, "median_chars": median,
            "garbage_ratio": round(doc_garbage, 4), "total_pages": len(pages), "min_chars": min_chars,
            "median_ratio": median_ratio}


def split_markdown_pages(md: str) -> dict[int, str]:
    """Разобрать .md с маркерами `[Стр. N]` на страницы {N: текст} (текст без заголовка документа и без самого маркера)."""
    marks = list(PAGE_RE.finditer(md))
    out: dict[int, str] = {}
    for i, m in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(md)
        out[int(m.group(1))] = md[m.end():end].strip()
    return out


def analyze_markdown(md: str, **kw: Any) -> dict[str, Any]:
    """Отчёт по готовому .md (для файлов, сделанных скриптом, и после замены страниц). Пустые страницы в .md отсутствуют."""
    pages = split_markdown_pages(md)
    return analyze({p: len(t) for p, t in pages.items()}, {p: garbage_ratio(t) for p, t in pages.items()}, **kw)


def replace_page_sections(md: str, new_pages: dict[int, str]) -> str:
    """Заменить в .md только секции указанных страниц (по маркерам). Отсутствующие секции вставляются по порядку номеров."""
    marks = list(PAGE_RE.finditer(md))
    header = md[: marks[0].start()] if marks else md
    sections: dict[int, str] = {}
    for i, m in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(md)
        sections[int(m.group(1))] = md[m.end():end].strip()
    for p, text in new_pages.items():
        if text.strip():
            sections[p] = text.strip()
        else:
            sections.pop(p, None)       # страница по-прежнему пустая: маркер не нужен (как в convert_folder.py)
    body = "\n\n".join(f"[Стр. {p}]\n\n{sections[p]}" for p in sorted(sections))
    return header.rstrip() + ("\n\n" if header.strip() else "") + body + "\n"


def group_consecutive(pages: list[int]) -> list[tuple[int, int]]:
    """[3,4,5,9,11,12] → [(3,5), (9,9), (11,12)] — подряд идущие страницы одной порцией (п. 6.6 ТЗ)."""
    out: list[tuple[int, int]] = []
    for p in sorted(set(pages)):
        if out and p == out[-1][1] + 1:
            out[-1] = (out[-1][0], p)
        else:
            out.append((p, p))
    return out
