#!/usr/bin/env python3
"""Зонд окружения Docling: ЗАПУСКАЕТСЯ ИНТЕРПРЕТАТОРОМ DOCLING (не нашим), печатает один JSON в stdout.

Только интроспекция (сигнатуры, поля, версии). Конвертация не выполняется, модели не загружаются, сеть не нужна.
Логика общая с воркером: workers/docling_introspect.py.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "workers"))

import docling_introspect as intro  # noqa: E402


def main() -> int:
    art = sys.argv[sys.argv.index("--artifacts") + 1] if "--artifacts" in sys.argv else None
    info = intro.introspect(art)
    # совместимость с verify_env: плоский вид + поле ocr_classes
    ocr = info.get("ocr_engines", {})
    info["ocr_classes"] = sorted(e["class"] for e in ocr.values())
    info["tesseract_cli"] = ocr.get("tesseract_cli", {}).get("binary")
    info["ocr_mode"] = bool(info.get("ocr_mode_values"))
    info["ocr_class_fields"] = {e["class"]: {"lang": e["has_lang"], "mode": e["has_mode"],
                                            "force_full_page_ocr": e["has_force_full_page_ocr"]} for e in ocr.values()
                                if e["class"] != "OcrAutoOptions"}
    print(json.dumps(info, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
