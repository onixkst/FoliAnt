"""Оценка VRAM (п. 5.5 ТЗ): «влезет ли модель с таким контекстом в видеопамять». Всегда приблизительная.

веса ≈ размер файла модели
KV-кэш = Σ по слоям голов_KV × (длина_K + длина_V) × min(num_ctx, окно) × байт_на_элемент × параллельных_запросов
(слои со скользящим окном ограничены окном, рекуррентные слои KV не имеют — ТЗ: 2 × слои × голов_KV × голова × num_ctx)
плюс запас на служебные буферы (настраиваемая константа, по умолчанию 0.75 ГБ).
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from .models import ModelInfo

GB = 1024 ** 3
MB = 1024 ** 2
# байт на элемент KV-кэша (q8_0: 34 байта на 32 значения, q4_0: 18 байт на 32)
KV_BYTES = {"f16": 2.0, "q8_0": 34 / 32, "q4_0": 18 / 32}
TIGHT_MARGIN_GB = 1.0        # «зелёный» — запас больше 1 ГБ (п. 5.5)
DEFAULT_OVERHEAD_GB = 0.5       # калибровка по реальному /api/ps (qwen3:8b, ctx 4096): факт 5.20 ГиБ при веса+KV = 5.43


@dataclass
class VramEstimate:
    level: str                       # green | yellow | red | unknown
    weights_gb: float
    kv_gb: float
    overhead_gb: float
    total_gb: float
    available_gb: float | None       # сколько реально доступно (None — GPU неизвестна)
    margin_gb: float | None          # available - total
    rough: bool
    reasons: list[str] = field(default_factory=list)   # rough_no_arch | rough_arch | no_gpu | ...

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        for k in ("weights_gb", "kv_gb", "overhead_gb", "total_gb", "available_gb", "margin_gb"):
            if d[k] is not None:
                d[k] = round(d[k], 2)
        return d


def kv_cache_bytes(m: ModelInfo, num_ctx: int, kv_type: str = "f16", parallel: int = 1) -> tuple[float, list[str]]:
    reasons: list[str] = []
    bpe = KV_BYTES.get(kv_type, 2.0)
    par = max(1, parallel)
    if m.kv_profile:      # пословный расчёт: слои со скользящим окном, рекуррентные слои, разные головы KV
        total = sum(c * h * (kl + vl) * (min(num_ctx, w) if w else num_ctx) * bpe
                    for c, h, kl, vl, w in m.kv_profile) * par + m.ssm_state_bytes * par
        if m.kv_rough:
            reasons.append("rough_arch")
        return float(total), reasons
    layers, heads_kv = m.layers, m.heads_kv
    head_dim = m.head_dim
    if head_dim is None and m.embedding_length and m.heads:
        head_dim = m.embedding_length // m.heads
    if not (layers and heads_kv and head_dim):
        # нет параметров архитектуры: грубо считаем ~0.125 МБ на 1000 токенов на 1 ГБ весов (эмпирика, помечено rough)
        reasons.append("rough_no_arch")
        approx = (m.size / GB) * 0.02 * (num_ctx / 1024) * parallel
        return approx * GB, reasons
    if m.kv_rough:
        reasons.append("rough_arch")
    per_token = 2 * layers * heads_kv * head_dim * bpe
    return per_token * num_ctx * max(1, parallel), reasons


def estimate(m: ModelInfo, num_ctx: int, *, available_mb: float | None, kv_type: str = "f16", parallel: int = 1,
             overhead_gb: float = DEFAULT_OVERHEAD_GB) -> VramEstimate:
    """`available_mb` — свободная VRAM плюс та, что уже занята моделями Ollama (она освободится/переиспользуется)."""
    weights = m.size
    kv, reasons = kv_cache_bytes(m, num_ctx, kv_type, parallel)
    total = weights + kv + overhead_gb * GB
    rough = bool(reasons)
    if available_mb is None:
        return VramEstimate("unknown", weights / GB, kv / GB, overhead_gb, total / GB, None, None, True,
                            reasons + ["no_gpu"])
    available = available_mb * MB
    margin = available - total
    if margin > TIGHT_MARGIN_GB * GB:
        level = "green"
    elif margin >= 0:
        level = "yellow"
    else:
        level = "red"
    return VramEstimate(level, weights / GB, kv / GB, overhead_gb, total / GB, available / GB, margin / GB, rough, reasons)


def available_vram_mb(gpu_free_mb: int | None, gpu_total_mb: int | None, ps: list[dict[str, Any]],
                      manual_gb: float = 0.0) -> float | None:
    """Сколько VRAM можно считать доступной для модели.

    Свободная память + память, которую сейчас держат модели Ollama. Если nvidia-smi нет — ручной ввод (всего).
    """
    held = sum(int(p.get("size_vram") or 0) for p in ps) / MB
    if gpu_free_mb is not None:
        cap = gpu_total_mb if gpu_total_mb is not None else gpu_free_mb + held
        return min(gpu_free_mb + held, cap)
    if manual_gb and manual_gb > 0:
        return manual_gb * 1024
    return None


def compare_with_fact(est: VramEstimate, ps_entry: dict[str, Any]) -> dict[str, Any]:
    """Сверка оценки с фактом из /api/ps: доля модели в VRAM и расхождение по объёму."""
    size = int(ps_entry.get("size") or 0)
    vram = int(ps_entry.get("size_vram") or 0)
    on_gpu = (vram / size) if size else None
    diff = ((est.total_gb * GB - size) / size) if size else None
    return {"size_gb": round(size / GB, 2), "size_vram_gb": round(vram / GB, 2),
            "gpu_fraction": None if on_gpu is None else round(on_gpu, 3),
            "partly_on_cpu": bool(size) and vram < size * 0.97,
            "estimate_diff": None if diff is None else round(diff, 3)}
