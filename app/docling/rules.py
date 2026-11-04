"""Правила предупреждений перед конвертацией (каталог п. 11 ТЗ): чистая функция по уже собранным данным."""
from __future__ import annotations

import os
import shutil
from dataclasses import dataclass, field
from typing import Any

from ..core.warnings import make, sort_warnings

MIN_FREE_GB = 2.0


@dataclass
class ConvertContext:
    python: str | None
    python_source: str
    capabilities: dict[str, Any] | None
    options: dict[str, Any]
    artifacts: dict[str, Any] | None = None        # результат inspect_artifacts (из последней проверки)
    artifacts_path: str | None = None
    offline: bool = True
    ollama_loaded: list[str] = field(default_factory=list)
    files: list[dict[str, Any]] = field(default_factory=list)   # из scan(): state, size, selected
    free_bytes: int | None = None
    ocr_langs_available: dict[str, list[str]] | None = None


def check_convert(c: ConvertContext) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    o, caps = c.options, c.capabilities or {}
    if not c.python:
        out.append(make("DOCLING_MISSING", reason=c.python_source, fix={"kind": "open_page", "page": "settings"}))
        return out
    art = c.artifacts or caps.get("artifacts") or {}
    if c.offline:
        if not c.artifacts_path:
            out.append(make("DOCLING_MODELS_MISSING", path="—", fix={"kind": "open_page", "page": "settings"}))
        elif art.get("path") == c.artifacts_path and (not art.get("exists") or art.get("missing")):
            out.append(make("DOCLING_MODELS_MISSING", path=c.artifacts_path, missing=", ".join(art.get("missing") or ["—"]),
                            fix={"kind": "open_page", "page": "settings"}))
    if o.get("do_ocr"):
        engine = o.get("ocr_engine")
        engines = caps.get("ocr_engines")
        if engines is not None and engine not in ("auto",) and engine not in engines:
            out.append(make("OCR_LANG_MISSING", level="error", engine=engine, lang="—", reason="engine_unavailable"))
        else:
            avail = (c.ocr_langs_available if c.ocr_langs_available is not None else caps.get("ocr_langs")) or {}
            have = avail.get(engine)
            if have is not None:
                missing = [lang for lang in o.get("ocr_langs", []) if lang not in have]
                if missing:
                    out.append(make("OCR_LANG_MISSING", engine=engine, lang=", ".join(missing)))
    torch = caps.get("torch") or {}
    wants_gpu = o.get("device") in ("auto", "cuda")
    if wants_gpu and torch and not torch.get("cuda") and "error" not in torch:
        out.append(make("DOCLING_NO_GPU"))
    if wants_gpu and torch.get("cuda") and c.ollama_loaded and not o.get("unload_ollama"):
        out.append(make("VRAM_SHARED", model=", ".join(c.ollama_loaded), fix={"kind": "unload_models"}))
    if o.get("portion_pages", 0) > 0 and caps and not caps.get("page_range"):
        out.append(make("DOCLING_NO_PAGE_RANGE"))
    changed = [f for f in c.files if f.get("selected", True) and f.get("state") == "changed"]
    if changed:
        out.append(make("SRC_CHANGED", file=changed[0]["name"] + (f" (+{len(changed) - 1})" if len(changed) > 1 else "")))
    newer = [f for f in c.files if f.get("selected", True) and f.get("state") == "md_newer"]
    if newer:
        out.append(make("MD_NEWER_THAN_SRC", file=newer[0]["name"] + (f" (+{len(newer) - 1})" if len(newer) > 1 else "")))
    if c.free_bytes is not None:
        need = sum(f.get("size") or 0 for f in c.files if f.get("selected", True)) * 0.3
        if c.free_bytes < max(MIN_FREE_GB * 1024 ** 3, need):
            out.append(make("DISK_LOW", free=round(c.free_bytes / 1024 ** 3, 1), path=c.artifacts_path or ""))
    return sort_warnings(out)


def free_disk(path: str) -> int | None:
    p = path
    while p and not os.path.exists(p):
        parent = os.path.dirname(p)
        if parent == p:
            break
        p = parent
    try:
        return shutil.disk_usage(p or ".").free
    except OSError:
        return None
