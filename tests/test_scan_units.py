"""M3: чистые части полного скана — нарезка (эквивалентность скрипту), промпты, «НЕТ», цитаты, иерархический итог."""
from __future__ import annotations

import ast
import asyncio
import bisect
import random
import re
import types

import pytest

from app.scan import answers, citations, final as FIN, options as SO, prompts as PR, windows as W
from conftest import ROOT

REF = ROOT / "reference" / "scan_all.py"


def load_reference(window: int, overlap: int) -> types.SimpleNamespace:
    """Функции `windows` и `make_pager` и промпт SYS_MAP — прямо из reference/scan_all.py (без запуска argparse)."""
    src = REF.read_text(encoding="utf-8")
    tree = ast.parse(src)
    keep = []
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name in ("windows", "make_pager"):
            keep.append(node)
        elif isinstance(node, ast.Assign) and any(getattr(t, "id", "") in ("PAGE_RE", "SYS_MAP") for t in node.targets):
            keep.append(node)
    ns: dict = {"re": re, "bisect": bisect, "a": types.SimpleNamespace(window=window, overlap=overlap)}
    exec(compile(ast.Module(body=keep, type_ignores=[]), str(REF), "exec"), ns)   # noqa: S102 — читаем свой же эталон
    return types.SimpleNamespace(**ns)


def sample_text(rnd: random.Random, pages: int) -> str:
    parts = ["# doc\n\n"]
    for p in range(1, pages + 1):
        parts.append(f"[Стр. {p}]\n\n")
        for _ in range(rnd.randint(0, 12)):
            parts.append("".join(rnd.choice("абвгде ijklmn 0123") for _ in range(rnd.randint(0, 400))) + "\n\n")
    return "".join(parts)


@pytest.mark.parametrize("window,overlap", [(10000, 1500), (10000, 500), (6000, 1500), (300, 50), (2000, 1999), (500, 0)])
def test_windows_and_pager_are_identical_to_reference_script(window, overlap):
    ref = load_reference(window, overlap)
    rnd = random.Random(window * 31 + overlap)
    for pages in (0, 1, 3, 9, 40):
        text = sample_text(rnd, pages)
        mine = list(W.windows(text, window, overlap))
        theirs = list(ref.windows(text))
        assert mine == theirs
        pm, pt = W.make_pager(text), ref.make_pager(text)
        for s, e in mine:
            assert pm(s, e) == pt(s, e)
        # и на произвольных границах, включая 0 и конец
        for _ in range(50):
            s = rnd.randint(0, len(text)); e = rnd.randint(s, len(text))
            assert pm(s, e) == pt(s, e)


def test_windows_edge_cases():
    assert list(W.windows("", 100, 10)) == []
    assert list(W.windows("abc", 100, 10)) == [(0, 3)]
    text = "x" * 50 + "\n" + "y" * 50          # перевод строки во второй половине → сдвиг к нему
    assert list(W.windows(text, 80, 0))[0] == (0, 50)
    assert W.make_pager("нет маркеров")(0, 5) == ""


def test_pager_formats():
    text = "[Стр. 3]\nаа\n[Стр. 4]\nбб\n[Стр. 7]\nвв"
    p = W.make_pager(text)
    assert p(0, 5) == "стр. 3" and p(0, 20) == "стр. 3-4" and p(len(text) - 3, len(text)) == "стр. 7"
    lo_hi = W.page_bounds(text)
    assert lo_hi(0, 20) == (3, 4) and W.page_bounds("пусто")(0, 3) == (None, None)


def test_token_windows_use_calibrated_chars_per_token():
    assert W.window_chars(10000, "chars", 2.0) == 10000
    assert W.window_chars(2000, "tokens", 3.0) == 6000 and W.window_chars(2000, "tokens", 2.0) == 4000
    text = "слово " * 5000
    assert len(W.plan(text, 1000, "tokens", 100, 3.0)) < len(W.plan(text, 1000, "tokens", 100, 2.0))


# ---------------------------------- промпты ------------------------------------------------
def test_balanced_prompts_reproduce_the_script_exactly():
    ref = load_reference(10000, 1500)
    msgs = PR.build_window(PR.DEFAULTS, question="Какие параметры?", doc="file", n=2, total=5, text="ТЕКСТ {не формат}",
                           lang_mode="off", lang_custom="", no_think=True)
    assert msgs[0] == {"role": "system", "content": ref.SYS_MAP + " /no_think"}
    expected = ("Вопрос: Какие параметры?\n\nФрагмент документа file (часть 2 из 5):\nТЕКСТ {не формат}\n\n"
                "Выпиши всё, что относится к вопросу: значения, условия, шаги, ключевые фразы дословно в кавычках. "
                "Если ничего нет, ответь: НЕТ.")
    assert msgs[1] == {"role": "user", "content": expected}
    src = REF.read_text(encoding="utf-8")
    assert "Выпиши всё, что относится к вопросу: значения, условия, шаги, " in src      # тот же текст, что в скрипте
    no_suffix = PR.build_window(PR.DEFAULTS, question="q", doc="d", n=1, total=1, text="t", lang_mode="off", lang_custom="", no_think=False)
    assert no_suffix[0]["content"] == ref.SYS_MAP


def test_language_instruction_variants_and_overrides():
    base = dict(question="q", doc="d", n=1, total=1, text="t", lang_custom="", no_think=False)
    assert "языке: тот же, что у вопроса" in PR.build_window(PR.DEFAULTS, lang_mode="question", **base)[1]["content"]
    assert "языке: русский" in PR.build_window(PR.DEFAULTS, lang_mode="ru", **base)[1]["content"]
    assert "языке: Klingon" in PR.build_window(PR.DEFAULTS, **{**base, "lang_custom": "Klingon"}, lang_mode="custom")[1]["content"]
    assert "языке" not in PR.build_window(PR.DEFAULTS, lang_mode="custom", **base)[1]["content"]       # пустой «другой» = без инструкции
    custom = PR.merged({"user": "Q={question}|{text}", "system": "  ", "bogus": "x"})
    assert custom["user"] == "Q={question}|{text}" and custom["system"] == PR.DEFAULTS["system"] and "bogus" not in custom
    f = PR.build_final(PR.DEFAULTS, key="final_user", question="Что?", joined="[a, стр. 1] x", lang_mode="off", lang_custom="", no_think=True)
    assert "Найденные выдержки:\n[a, стр. 1] x\n\nСоставь полный ответ" in f[1]["content"] and f[0]["content"].endswith("/no_think")
    fold = PR.build_final(PR.DEFAULTS, key="fold_user", question="Что?", joined="J", doc="файл", lang_mode="off", lang_custom="", no_think=False)
    assert "Выдержки из документа файл:\nJ" in fold[1]["content"]


# ---------------------------------- «НЕТ» -------------------------------------------------
@pytest.mark.parametrize("text,expected", [
    ("НЕТ", "none"), ("нет", "none"), ("Нет.", "none"), ("  **НЕТ**  \n", "none"), ("«НЕТ»", "none"), ("НЕТ!", "none"),
    ("НЕТ, в этом фрагменте нет информации", "none"),
    ("НЕТ, но в таблице указано значение 5 В", "found"),                       # цифры → находка
    ("Нет данных, однако: «параметр X равен нулю при старте»", "found"),        # цитата → находка
    ("Нет упоминаний. " + "Далее подробное описание режима работы устройства. " * 3, "found"),   # длиннее 40
    ("Нетипичное значение параметра равно ноль", "found"),                        # «Нетипичное» не «НЕТ»
    ("Напряжение питания 5 В", "found"), ("", "empty"), ("   \n", "empty"),
])
def test_none_detection(text, expected):
    assert answers.classify(text) == expected


def test_none_words_are_configurable():
    words = answers.parse_none_words("NONE; нет ,")
    assert words == ["none", "нет"] and answers.classify("None.", words) == "none" and answers.classify("NO", words) == "found"
    assert answers.parse_none_words("") == ["нет"]


def test_extract_quotes():
    a = 'Найдено: «Питание осуществляется от 5 В», также “Ток не более 120 мА” и "Режим ожидания включён"; «коротко»; «Питание осуществляется от 5 В».'
    assert answers.extract_quotes(a) == ["Питание осуществляется от 5 В", "Ток не более 120 мА", "Режим ожидания включён"]
    assert answers.extract_quotes("без цитат") == [] and answers.extract_quotes("«коротко»") == []


# ---------------------------------- цитаты ------------------------------------------------
WINDOW = ("Раздел 2.\nПитание узла осуществляется от источника напряжением 5 В;\nпотребляемый ток не превышает\n120 мА.\n"
          "Для REG\\_0x1F значение по умол-\nчанию равно **0xFF**. Режим «Ёлка» включается кнопкой.")


@pytest.fixture(params=["difflib", "rapidfuzz"])
def fuzz_backend(request, monkeypatch):
    if request.param == "difflib":
        monkeypatch.setattr(citations, "_fuzz", None)
    elif citations._fuzz is None:
        pytest.skip("rapidfuzz не установлен")
    return request.param


def test_citation_statuses(fuzz_backend):
    wn = citations.normalize(WINDOW)
    assert citations.check_quote("Питание узла осуществляется от источника напряжением 5 В", wn)[0] == "ok"
    assert citations.check_quote("потребляемый ток не превышает 120 мА", wn)[0] == "ok"              # переводы строк
    assert citations.check_quote("PITANIE узла", wn)[0] == "bad"
    assert citations.check_quote("для reg_0x1f значение по умолчанию равно 0xff", wn)[0] == "ok"      # экранирование, дефис-перенос, регистр
    assert citations.check_quote("режим «елка» включается кнопкой", wn)[0] == "ok"                     # ё → е
    status, score = citations.check_quote("Питание узла осуществляется от источника напряжением 6 В", wn)
    assert status == "near" and 0.9 <= score < 1.0                                                      # одна цифра
    status, score = citations.check_quote("Совершенно выдуманная фраза о турбинах и реакторах", wn)
    assert status == "bad" and score < 0.9


def test_citation_with_ellipsis_checks_each_part_and_takes_the_worst(fuzz_backend):
    wn = citations.normalize(WINDOW)
    assert citations.check_quote("Питание узла осуществляется ... напряжением 5 В", wn)[0] == "ok"
    assert citations.check_quote("Питание узла осуществляется … а здесь выдумка про антиматерию", wn)[0] == "bad"


def test_check_answer_and_summary(fuzz_backend):
    ans = "- «Питание узла осуществляется от источника напряжением 5 В»\n- «Выдумка про антиматерию и турбины»\n- «Ток не превышает 120 мА»"
    res = citations.check_answer(ans, WINDOW)
    assert [r["status"] for r in res] == ["ok", "bad", "near"] or [r["status"] for r in res][:2] == ["ok", "bad"]
    s = citations.summarize(res)
    assert s["ok"] >= 1 and s["bad"] >= 1 and sum(s.values()) == 3
    assert citations.check_answer("без кавычек", WINDOW) == []


def test_fuzzy_threshold_is_configurable(fuzz_backend):
    wn = citations.normalize(WINDOW)
    q = "Питание узла осуществляется от источника напряжением 6 В"
    assert citations.check_quote(q, wn, 0.99)[0] == "bad" and citations.check_quote(q, wn, 0.8)[0] == "near"


# ---------------------------------- итог --------------------------------------------------
class FakeAsk:
    def __init__(self):
        self.calls: list[tuple[str, str, int]] = []

    async def __call__(self, kind: str, doc: str, joined: str) -> str:
        self.calls.append((kind, doc, len(joined)))
        return f"{kind}:{doc}:{len(joined)}"


def test_final_single_call_when_it_fits():
    ask = FakeAsk()
    res = asyncio.run(FIN.build({"a": ["[a, стр. 1] x" * 5], "b": ["[b] y"]}, 10_000, ask))
    assert res.calls == 1 and res.levels == 1 and not res.two_stage and ask.calls[0][0] == "final" and res.text.startswith("final::")


def test_final_two_stage_summaries_per_file_then_overall():
    ask = FakeAsk()
    items = {"a": ["[a] " + "x" * 400] * 3, "b": ["[b] " + "y" * 400] * 3}
    res = asyncio.run(FIN.build(items, 2000, ask))
    assert res.two_stage and res.levels >= 2
    kinds = [c[0] for c in ask.calls]
    assert kinds.count("fold") >= 2 and kinds[-1] == "final" and set(res.per_doc) == {"a", "b"}
    assert all(c[2] <= 2000 for c in ask.calls)       # ни один запрос не превысил бюджет


def test_final_recurses_when_one_file_does_not_fit():
    ask = FakeAsk()
    items = {"a": ["[a] " + "x" * 300] * 20}
    res = asyncio.run(FIN.build(items, 1000, ask))
    assert res.calls >= 9 and res.levels >= 2 and all(c[2] <= 1000 for c in ask.calls) and ask.calls[-1][0] == "final" and res.clipped == 0


def test_final_clips_a_single_oversized_finding_and_reports_it():
    ask = FakeAsk()
    res = asyncio.run(FIN.build({"a": ["z" * 5000, "short"]}, 1000, ask))
    assert res.clipped == 1 and all(c[2] <= 1000 for c in ask.calls)


def test_final_per_file_mode_has_no_overall_step():
    ask = FakeAsk()
    res = asyncio.run(FIN.build({"a": ["[a] 1"], "b": ["[b] 2"], "c": []}, 5000, ask, mode="per_file"))
    assert [c[0] for c in ask.calls] == ["fold", "fold"] and res.text.startswith("## a\n\n") and "## b" in res.text and "## c" not in res.text
    assert asyncio.run(FIN.build({}, 100, FakeAsk())).text == ""


def test_final_budget_never_below_floor():
    assert FIN.final_budget_chars(8192, 2000, 3000, 3.0) > 10000
    assert FIN.final_budget_chars(1024, 2000, 3000, 3.0) == 500


# ---------------------------------- параметры ---------------------------------------------
def test_scan_options_validation():
    d = SO.validate({})
    assert d["window_size"] == 10000 and d["overlap"] == 1500 and d["glob"] == "*.md" and d["prompts"] == {}
    assert SO.validate({"window_size": 6000, "prompts": {"user": "Q {question}", "system": PR.DEFAULTS["system"], "x": "y"}})["prompts"] == {"user": "Q {question}"}
    for bad in ({"window_size": 100}, {"overlap": 20000}, {"window_unit": "words"}, {"parallel": 0}, {"first": "yes"},
                {"citations_threshold": 0.2}, {"window_size": 1000, "overlap": 1000}):
        with pytest.raises(SO.ScanOptionError):
            SO.validate(bad)
    assert SO.spec()["defaults"]["answer_lang"] == "question"


def test_truncation_detection_uses_real_ollama_0_40_11_behaviour():
    from app.scan.engine import is_truncated
    # реальные данные ПК (verify_samples): промпт ≈ 2800 токенов (8300 симв. при 2,96 симв./ток.), num_ctx 1024 → prompt_eval_count 514
    assert is_truncated(8300, 514, 1024, 2.96)
    assert is_truncated(30000, 8190, 8192, 3.0)                      # у самой границы
    assert not is_truncated(8000, 2700, 8192, 3.0)                   # помещается, счёт честный
    assert not is_truncated(24000, 7900, 8192, 3.0)                  # впритык, но счёт совпал с ожидаемым
    assert not is_truncated(8300, 0, 1024, 2.96)                     # нет prompt_eval_count — судить нельзя
    assert not is_truncated(8300, 2800, 1024, 2.96)                  # сервер насчитал полный промпт — не усекает
