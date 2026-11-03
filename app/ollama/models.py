"""Список моделей: разбор /api/tags + /api/show, деление на LLM и эмбеддинг-модели (п. 5.2 ТЗ)."""
from __future__ import annotations

import asyncio
import re
from dataclasses import asdict, dataclass, field
from typing import Any

from .client import OllamaClient, OllamaError

EMBED_NAME_RE = re.compile(r"(embed|bge|e5[-_:]|gte|minilm|mxbai|nomic|arctic|jina-)", re.I)
EMBED_ARCHS = {"bert", "nomic-bert", "jina-bert-v2", "modern-bert", "xlm-roberta", "embeddinggemma"}


@dataclass
class ModelInfo:
    name: str
    size: int = 0                          # байт на диске
    digest: str = ""
    modified_at: str = ""
    family: str = ""
    parameter_size: str = ""
    quantization: str = ""
    architecture: str = ""
    context_length: int | None = None      # максимальный контекст модели
    capabilities: list[str] | None = None  # None — версия Ollama их не отдаёт
    layers: int | None = None
    heads: int | None = None
    heads_kv: int | None = None
    embedding_length: int | None = None
    head_dim: int | None = None            # key_length, если модель его задаёт
    kv_rough: bool = False                 # архитектура с нестандартным KV-кэшем (SWA, SSM): оценка грубая
    kind: str = "llm"                      # llm | embedding
    kind_source: str = "default"           # capabilities | heuristic | manual | default
    show_error: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def classify(name: str, capabilities: list[str] | None, architecture: str, family: str,
             override: str | None = None) -> tuple[str, str]:
    """Вид модели: ручная пометка → возможности → эвристика по имени/архитектуре → LLM."""
    if override in ("llm", "embedding"):
        return override, "manual"
    if capabilities:
        if "embedding" in capabilities and "completion" not in capabilities:
            return "embedding", "capabilities"
        if "completion" in capabilities:
            return "llm", "capabilities"
    if architecture.lower() in EMBED_ARCHS or family.lower() in EMBED_ARCHS or EMBED_NAME_RE.search(name):
        return "embedding", "heuristic"
    return "llm", "default"


def _int(v: Any) -> int | None:
    try:
        return int(v) if v is not None else None
    except (TypeError, ValueError):
        return None


def parse_model(tag: dict[str, Any], show: dict[str, Any] | None, override: str | None = None) -> ModelInfo:
    """Собрать ModelInfo. `show` может быть None (ошибка /api/show) — тогда остаются данные из /api/tags."""
    name = tag.get("name") or tag.get("model") or "?"
    details = {**(tag.get("details") or {}), **((show or {}).get("details") or {})}
    info = (show or {}).get("model_info") or {}
    arch = str(info.get("general.architecture") or details.get("family") or "")

    def key(suffix: str) -> Any:
        for k in (f"{arch}.{suffix}",):
            if k in info:
                return info[k]
        return None

    caps = (show or {}).get("capabilities")
    m = ModelInfo(
        name=name, size=int(tag.get("size") or 0), digest=str(tag.get("digest") or ""),
        modified_at=str(tag.get("modified_at") or ""), family=str(details.get("family") or ""),
        parameter_size=str(details.get("parameter_size") or ""), quantization=str(details.get("quantization_level") or ""),
        architecture=arch, context_length=_int(key("context_length")),
        capabilities=list(caps) if isinstance(caps, list) else None,
        layers=_int(key("block_count")), heads=_int(key("attention.head_count")),
        heads_kv=_int(key("attention.head_count_kv")), embedding_length=_int(key("embedding_length")),
        head_dim=_int(key("attention.key_length")),
    )
    # head_count / head_count_kv у некоторых архитектур — массивы по слоям: берём максимум
    for attr, suffix in (("heads", "attention.head_count"), ("heads_kv", "attention.head_count_kv")):
        raw = key(suffix)
        if isinstance(raw, list) and raw:
            setattr(m, attr, max(int(x) for x in raw if x))
    m.kv_rough = any(("sliding_window" in k or ".ssm." in k or "linear_attention" in k or "full_attention_interval" in k)
                     for k in info) or None in (m.layers, m.heads_kv, m.embedding_length)
    m.kind, m.kind_source = classify(name, m.capabilities, arch, m.family, override)
    return m


class ModelCatalog:
    """Кэш списка моделей. /api/show вызывается только для новых/изменившихся моделей (по digest)."""

    def __init__(self) -> None:
        self._show_cache: dict[tuple[str, str], dict[str, Any] | str] = {}
        self.models: list[ModelInfo] = []
        self.error: str | None = None

    async def refresh(self, client: OllamaClient, overrides: dict[str, str] | None = None,
                      concurrency: int = 4) -> list[ModelInfo]:
        overrides = overrides or {}
        tags = await client.tags()
        sem = asyncio.Semaphore(concurrency)

        async def one(tag: dict[str, Any]) -> ModelInfo:
            ck = (tag.get("name", ""), str(tag.get("digest", "")))
            cached = self._show_cache.get(ck)
            err = None
            if isinstance(cached, dict):
                show = cached
            else:
                async with sem:
                    try:
                        show = await client.show(ck[0])
                        self._show_cache[ck] = show
                    except OllamaError as exc:
                        show, err = None, str(exc)
            mi = parse_model(tag, show, overrides.get(ck[0]))
            mi.show_error = err
            return mi

        models = await asyncio.gather(*(one(t) for t in tags))
        live = {(t.get("name", ""), str(t.get("digest", ""))) for t in tags}
        for k in [k for k in self._show_cache if k not in live]:
            del self._show_cache[k]
        self.models = sorted(models, key=lambda m: m.name.lower())
        self.error = None
        return self.models

    def reclassify(self, overrides: dict[str, str]) -> None:
        """Применить ручные пометки вида к уже загруженному списку (без запросов к Ollama)."""
        for m in self.models:
            m.kind, m.kind_source = classify(m.name, m.capabilities, m.architecture, m.family, overrides.get(m.name))

    def get(self, name: str) -> ModelInfo | None:
        for m in self.models:
            if m.name == name:
                return m
        if ":" not in name:                      # `qwen3` ≡ `qwen3:latest`
            return self.get(f"{name}:latest")
        return None
