"""Промпты полного скана (Приложение C ТЗ): шаблоны по умолчанию и подстановка плейсхолдеров."""
from __future__ import annotations

from typing import Any

DEFAULTS: dict[str, str] = {
    "system": ("Ты ищешь информацию в части документа. Отвечай только по приведённому тексту. "
               "Если относящейся к вопросу информации нет, ответь ровно одним словом: НЕТ."),
    "user": ("Вопрос: {question}\n\nФрагмент документа {doc} (часть {n} из {total}):\n{text}\n\n"
             "Выпиши всё, что относится к вопросу: значения, условия, шаги, ключевые фразы дословно в кавычках. "
             "Если ничего нет, ответь: НЕТ.\n{lang_instruction}"),
    "lang": ("Документ может быть на любом языке. Цитаты приводи дословно на языке оригинала, "
             "остальной текст пиши на языке: {answer_lang}."),
    "final_system": "Ты составляешь ответ только по найденным выдержкам. Ничего не добавляй от себя.",
    "final_user": ("Вопрос: {question}\n\nНайденные выдержки:\n{joined}\n\n"
                   "Составь полный ответ, сохрани числа и цитаты, после утверждений указывай источник в виде [файл, стр.].\n"
                   "{lang_instruction}"),
    "rag_system": "Отвечай только по приведённым фрагментам. Если ответа в них нет, так и скажи.",
    "rag_user": ("Вопрос: {question}\n\nФрагменты:\n{chunks}\n\n"
                 "Ответь на вопрос и укажи источник в виде [файл, стр.].\n{lang_instruction}"),
    "fold_user": ("Вопрос: {question}\n\nВыдержки из документа {doc}:\n{joined}\n\n"
                  "Сведи выдержки в краткий связный ответ по этому документу, сохрани числа, цитаты и ссылки [файл, стр.].\n"
                  "{lang_instruction}"),
}
PROMPT_KEYS = tuple(DEFAULTS)
NO_THINK_SUFFIX = " /no_think"
LANG_NAMES = {"ru": "русский", "en": "английский"}
PLACEHOLDERS = ("question", "doc", "n", "total", "text", "joined", "chunks", "lang_instruction", "answer_lang")


def render(template: str, **values: Any) -> str:
    """Подстановка `{имя}` без `str.format`: в тексте документа и в шаблонах бывают фигурные скобки."""
    out = template
    for k, v in values.items():
        out = out.replace("{" + k + "}", str(v))
    return out


def answer_lang_name(mode: str, custom: str = "") -> str | None:
    """Название языка для `{answer_lang}`; None — инструкцию не добавлять."""
    if mode == "off":
        return None
    if mode == "question":
        return "тот же, что у вопроса"
    if mode == "custom":
        return custom.strip() or None
    return LANG_NAMES.get(mode, mode)


def lang_instruction(prompts: dict[str, str], mode: str, custom: str = "") -> str:
    name = answer_lang_name(mode, custom)
    return "" if name is None else render(prompts["lang"], answer_lang=name)


def merged(overrides: dict[str, str] | None) -> dict[str, str]:
    out = dict(DEFAULTS)
    for k, v in (overrides or {}).items():
        if k in out and isinstance(v, str) and v.strip():
            out[k] = v
    return out


def build_window(prompts: dict[str, str], *, question: str, doc: str, n: int, total: int, text: str,
                 lang_mode: str, lang_custom: str, no_think: bool) -> list[dict[str, str]]:
    system = prompts["system"] + (NO_THINK_SUFFIX if no_think else "")
    user = render(prompts["user"], question=question, doc=doc, n=n, total=total, text=text,
                  lang_instruction=lang_instruction(prompts, lang_mode, lang_custom)).rstrip()
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def build_final(prompts: dict[str, str], *, key: str, question: str, joined: str, doc: str = "",
                lang_mode: str, lang_custom: str, no_think: bool) -> list[dict[str, str]]:
    """key: final_user (итог) | fold_user (свёртка по файлу или группе)."""
    system = prompts["final_system"] + (NO_THINK_SUFFIX if no_think else "")
    user = render(prompts[key], question=question, joined=joined, doc=doc,
                  lang_instruction=lang_instruction(prompts, lang_mode, lang_custom)).rstrip()
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def build_rag(prompts: dict[str, str], *, question: str, chunks: str, lang_mode: str, lang_custom: str,
              no_think: bool) -> list[dict[str, str]]:
    system = prompts["rag_system"] + (NO_THINK_SUFFIX if no_think else "")
    user = render(prompts["rag_user"], question=question, chunks=chunks,
                  lang_instruction=lang_instruction(prompts, lang_mode, lang_custom)).rstrip()
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]
