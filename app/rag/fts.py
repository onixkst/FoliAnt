"""Ключевой поиск (п. 8.5 ТЗ): нормализация и лёгкая морфология для FTS5, построение запроса, слова для подсветки.

В индекс FTS5 кладётся не исходный текст, а его «основы» (snowball, русский/английский); запрос приводится к тем же основам.
Токены с цифрами и символами (`REG_0x1F`, `I2C`, `E07`) не стеммируются: `_` разбивает их на `reg` и `0x1f`, а фраза
из двух токенов в кавычках находит их рядом — без искажений. Без `snowballstemmer` слова ≥ 4 букв ищутся по префиксу.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache

try:
    import snowballstemmer
    _RU = snowballstemmer.stemmer("russian")
    _EN = snowballstemmer.stemmer("english")
except Exception:                                   # noqa: BLE001
    _RU = _EN = None

TOKEN_RE = re.compile(r"[^\W_]+", re.UNICODE)
QUOTED_RE = re.compile(r'"([^"]+)"|«([^»]+)»|“([^”]+)”')
CYR = re.compile(r"[а-яё]")
STOP = frozenset("""и в во не что он на я с со как а то все она так его но да ты к у же вы за бы по только ее мне было вот от меня еще нет о из ему
теперь когда даже ну вдруг ли если уже или ни быть был него до вас нибудь опять уж вам сказал ведь там потом себя ничего ей может они тут где есть
надо ней для мы тебя их чем была сам чтоб без будто чего раз тоже себе под будет ж тогда кто этот того потому этого какой совсем ним здесь этом один
почти мой тем чтобы нее сейчас были куда зачем всех никогда можно при два об другой хоть после над больше тот через эти нас про всего них какая
много разве три эту моя впрочем хорошо свою этой перед иногда лучше чуть том нельзя такой им более всегда конечно всю между какие какое каком
the a an and or of to in on for with is are was were be by at as it this that from which what when where how does do not""".split())
HAS_DIGIT = re.compile(r"\d")


def norm(word: str) -> str:
    return word.lower().replace("ё", "е")


@lru_cache(maxsize=300_000)
def stem(word: str) -> str:
    """Основа слова; слова с цифрами и короткие — без изменений."""
    w = norm(word)
    if len(w) < 4 or HAS_DIGIT.search(w):
        return w
    if _RU is not None and CYR.search(w):
        return _RU.stemWord(w)
    if _EN is not None and w.isascii():
        return _EN.stemWord(w)
    return w


def tokens(text: str) -> list[str]:
    return TOKEN_RE.findall(text or "")


def index_text(text: str) -> str:
    """Текст для FTS5: основы слов через пробел."""
    return " ".join(stem(t) for t in tokens(text))


@dataclass
class Query:
    match: str = ""                                  # выражение MATCH для FTS5 ('' — искать нечего)
    terms: list[str] = field(default_factory=list)   # основы для подсветки и для проверки совпадения слов

    def __bool__(self) -> bool:
        return bool(self.match)


def _term(stems: list[str], prefix: bool) -> str:
    q = '"' + " ".join(s.replace('"', "") for s in stems) + '"'
    return q + " *" if prefix else q


def build_query(text: str, *, mode: str = "any", drop_stop: bool = True) -> Query:
    """mode: any (любой из терминов, ранжирование bm25) | all (все термины)."""
    phrases = [m for g in QUOTED_RE.findall(text or "") for m in g if m]
    rest = QUOTED_RE.sub(" ", text or "")
    parts: list[str] = []
    terms: list[str] = []
    use_prefix = _RU is None                          # без морфологии — поиск по префиксу
    for ph in phrases:
        st = [stem(t) for t in tokens(ph)]
        if st:
            parts.append(_term(st, False))
            terms.extend(st)
    words: list[str] = []
    joined: list[list[str]] = []
    for chunk in rest.split():                        # «REG_0x1F», «I2C-шина» — один термин из нескольких токенов
        toks = tokens(chunk)
        if len(toks) > 1 and re.search(r"[_\-./]", chunk.strip(".,;:!?()")):
            joined.append(toks)
        else:
            words.extend(toks)
    if drop_stop and len(words) > 1:
        kept = [w for w in words if norm(w) not in STOP]
        words = kept or words
    seen: set[str] = set()
    for w in words:
        s = stem(w)
        if s in seen:
            continue
        seen.add(s)
        parts.append(_term([s], use_prefix and len(s) >= 4 and not HAS_DIGIT.search(s)))
        terms.append(s)
    for toks in joined:
        st = [stem(x) for x in toks]
        parts.append(_term(st, False))
        terms.extend(st)
    if not parts:
        return Query()
    sep = " AND " if mode == "all" else " OR "
    uniq = list(dict.fromkeys(parts))
    return Query(sep.join(uniq), list(dict.fromkeys(terms)))


def highlight_words(text: str, terms: list[str]) -> list[str]:
    """Слова из `text`, чья основа входит в `terms` (в исходном написании) — для подсветки в просмотрщике."""
    ts = set(terms)
    out: list[str] = []
    for w in tokens(text):
        if stem(w) in ts and w not in out:
            out.append(w)
    return out[:40]
