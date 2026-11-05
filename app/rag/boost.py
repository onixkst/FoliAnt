"""Улучшение отбора для RAG и гибрида средствами языковой модели: гипотетический ответ (HyDE) и переранжирование чанков.

Обе операции стоят дополнительных запросов к модели и поэтому включаются настройками `rag.hyde` и `rag.rerank`; при любой ошибке
модели отбор остаётся таким, каким был до них.
"""
from __future__ import annotations

import json
import logging
import re
from typing import Any

from ..ollama import params as P
from ..ollama.client import OllamaDown, OllamaError
from .retrieve import Hit

log = logging.getLogger("foliant.rag")

HYDE_WORDS = 80
HYDE_SYSTEM = ("Ты помогаешь искать информацию в документах. Напиши короткий правдоподобный ответ на вопрос "
               f"(не более {HYDE_WORDS} слов) так, как он мог бы быть записан в самом документе. Без вступлений и пояснений.")
RERANK_SYSTEM = ("Ты оцениваешь, насколько фрагменты документов относятся к вопросу. Ответь только JSON-списком целых чисел от 0 до 10, "
                 "по одному на каждый фрагмент в том же порядке: 0 — не относится, 10 — прямо отвечает на вопрос.")
EXCERPT_CHARS = 500


def _options(ollama, model: str, params: dict[str, Any], predict: int) -> dict[str, Any]:
    info = ollama.catalog.get(model)
    return P.build_request({**params, "num_predict": predict, "think": False}, capabilities=info.capabilities if info is not None else None)


async def hypothetical_answer(ollama, model: str, question: str, params: dict[str, Any]) -> str:
    """Короткий ответ-гипотеза на вопрос; пустая строка, если модель не ответила (отбор тогда идёт по самому вопросу)."""
    req = _options(ollama, model, params, 200)
    try:
        res = await ollama.client.chat(model, [{"role": "system", "content": HYDE_SYSTEM}, {"role": "user", "content": question}],
                                       options=req["options"], think=req.get("think"), keep_alive=req.get("keep_alive"))
    except OllamaDown:
        raise
    except OllamaError as exc:
        log.info("HyDE: модель не ответила: %s", exc)
        return ""
    return res.content.strip()[:1500]


def parse_scores(text: str, count: int) -> list[float] | None:
    """Оценки из ответа модели: JSON-список либо просто числа по порядку; None — разобрать не удалось."""
    nums: list[float] | None = None
    m = re.search(r"\[[^\[\]]*\]", text)
    if m:
        try:
            raw = json.loads(m.group(0))
            nums = [float(x) for x in raw if isinstance(x, (int, float)) and not isinstance(x, bool)]
        except ValueError:
            nums = None
    if nums is None:
        nums = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", text)]
    return [min(10.0, max(0.0, x)) for x in nums[:count]] if len(nums) >= count else None


async def rerank(ollama, model: str, question: str, hits: list[Hit], keep: int, params: dict[str, Any]) -> tuple[list[Hit], bool]:
    """Переупорядочить чанки по оценке модели и оставить `keep` лучших. Равные оценки сохраняют прежний порядок.
    Второй элемент — удалось ли переранжирование (при неудаче возвращаются первые `keep` чанков как были)."""
    if len(hits) <= 1:
        return hits[:keep], True
    listing = "\n\n".join(f"[{i + 1}] {h.text[:EXCERPT_CHARS]}" for i, h in enumerate(hits))
    req = _options(ollama, model, params, 20 + 6 * len(hits))
    try:
        res = await ollama.client.chat(
            model, [{"role": "system", "content": RERANK_SYSTEM}, {"role": "user", "content": f"Вопрос: {question}\n\nФрагменты:\n{listing}"}],
            options=req["options"], think=req.get("think"), keep_alive=req.get("keep_alive"))
    except OllamaDown:
        raise
    except OllamaError as exc:
        log.info("rerank: модель не ответила: %s", exc)
        return hits[:keep], False
    scores = parse_scores(res.content, len(hits))
    if scores is None:
        return hits[:keep], False
    order = sorted(range(len(hits)), key=lambda i: (-scores[i], i))
    return [hits[i] for i in order[:keep]], True
