"""Итоговый ответ с иерархической свёрткой (п. 8.2, улучшение 5): вместо обрезки находок — многоступенчатый итог."""
from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

MAX_LEVELS = 6

# ask(messages_kind, doc, joined) -> текст ответа; вызывает движок (промпты и модель — его забота)
Ask = Callable[[str, str, str], Awaitable[str]]


@dataclass
class FoldResult:
    text: str = ""
    calls: int = 0
    levels: int = 0                       # 1 — одноступенчатый итог, >1 — иерархический
    per_doc: dict[str, str] = field(default_factory=dict)
    clipped: int = 0                      # сколько выдержек пришлось обрезать (одна не помещается в бюджет)

    @property
    def two_stage(self) -> bool:
        return self.levels > 1


def format_finding(doc: str, where: str, text: str) -> str:
    return f"[{doc}{', ' + where if where else ''}] {text}"


def final_budget_chars(num_ctx: int, num_predict: int, overhead_chars: int, chars_per_token: float,
                       overhead_tokens: int = 250) -> int:
    """Сколько символов выдержек помещается в итоговый запрос."""
    tokens = num_ctx - max(num_predict, 0) - overhead_tokens - int(overhead_chars / max(chars_per_token, 0.5))
    return max(500, int(tokens * chars_per_token))


def _batches(items: list[str], budget: int) -> tuple[list[list[str]], int]:
    """Жадное разбиение на группы ≤ budget символов (с разделителем). Слишком длинную выдержку обрезаем."""
    out: list[list[str]] = []
    cur: list[str] = []
    size = 0
    clipped = 0
    for it in items:
        if len(it) > budget:
            it = it[:budget]
            clipped += 1
        add = len(it) + (2 if cur else 0)
        if cur and size + add > budget:
            out.append(cur)
            cur, size = [], 0
            add = len(it)
        cur.append(it)
        size += add
    if cur:
        out.append(cur)
    return out, clipped


async def _fold(items: list[str], doc: str, budget: int, ask: Ask, res: FoldResult, kind: str) -> str:
    """Свернуть список выдержек одного документа/группы в один текст (рекурсивно, пока не поместится)."""
    level = 0
    while True:
        joined = "\n\n".join(items)
        if len(joined) <= budget or level >= MAX_LEVELS:
            if len(joined) > budget:
                joined = joined[:budget]
                res.clipped += 1
            res.calls += 1
            res.levels = max(res.levels, level + 1)
            return await ask(kind, doc, joined)
        groups, clipped = _batches(items, budget)
        res.clipped += clipped
        level += 1
        items = []
        for g in groups:
            res.calls += 1
            items.append(await ask("fold", doc, "\n\n".join(g)))
        res.levels = max(res.levels, level)


async def build(findings_by_doc: dict[str, list[str]], budget: int, ask: Ask, *, mode: str = "joined") -> FoldResult:
    """findings_by_doc: {документ: [отформатированные выдержки]}. mode: joined | per_file."""
    res = FoldResult()
    docs = [d for d, f in findings_by_doc.items() if f]
    if not docs:
        return res
    if mode == "per_file":
        for d in docs:
            res.per_doc[d] = await _fold(findings_by_doc[d], d, budget, ask, res, "fold")
        res.text = "\n\n".join(f"## {d}\n\n{t}" for d, t in res.per_doc.items())
        return res
    all_items = [x for d in docs for x in findings_by_doc[d]]
    joined = "\n\n".join(all_items)
    if len(joined) <= budget:
        res.calls = 1
        res.levels = 1
        res.text = await ask("final", "", joined)
        return res
    # двухступенчатый: сначала по файлам, затем сводим сводки
    summaries: list[str] = []
    for d in docs:
        s = await _fold(findings_by_doc[d], d, budget, ask, res, "fold")
        res.per_doc[d] = s
        summaries.append(format_finding(d, "", s))
    res.levels = max(res.levels, 2)
    res.text = await _fold(summaries, "", budget, ask, res, "final")
    res.levels = max(res.levels, 2)
    return res
