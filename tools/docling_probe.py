#!/usr/bin/env python3
"""Зонд окружения Docling: ЗАПУСКАЕТСЯ ИНТЕРПРЕТАТОРОМ DOCLING (не нашим), печатает один JSON в stdout.

Только интроспекция (сигнатуры, поля, версии). Конвертация не выполняется, модели не загружаются, сеть не нужна.
Используется tools/verify_env.py и (позже) воркером для чек-листа установки.
"""
from __future__ import annotations

import importlib
import importlib.metadata as md
import inspect
import json
import os
import shutil
import sys

os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")


def version(name: str) -> str | None:
    try:
        return md.version(name)
    except md.PackageNotFoundError:
        return None


def try_import(name: str):
    try:
        return importlib.import_module(name), None
    except Exception as exc:  # noqa: BLE001
        return None, f"{type(exc).__name__}: {exc}"


def main() -> int:
    out: dict = {"python": sys.version.split()[0], "executable": sys.executable, "errors": []}
    out["dist"] = {n: version(n) for n in ("docling", "docling-slim", "docling-core", "docling-ibm-models",
                                           "docling-parse", "torch", "easyocr", "rapidocr", "rapidocr-onnxruntime",
                                           "tesserocr", "onnxruntime", "pypdfium2")}
    conv, err = try_import("docling.document_converter")
    if conv is None:
        out["docling_importable"] = False
        out["errors"].append(err)
        print(json.dumps(out, ensure_ascii=False))
        return 0
    out["docling_importable"] = True
    try:
        params = list(inspect.signature(conv.DocumentConverter.convert).parameters)
        out["convert_params"] = params
        out["page_range"] = "page_range" in params
    except Exception as exc:  # noqa: BLE001
        out["errors"].append(f"convert signature: {exc}")
    core, err = try_import("docling_core.types.doc.document")
    if core is not None:
        try:
            ex = list(inspect.signature(core.DoclingDocument.export_to_markdown).parameters)
            out["export_params"] = ex
            out["page_no_export"] = "page_no" in ex
            out["page_break_placeholder"] = "page_break_placeholder" in ex
        except Exception as exc:  # noqa: BLE001
            out["errors"].append(f"export signature: {exc}")
    else:
        out["errors"].append(err)
    po, err = try_import("docling.datamodel.pipeline_options")
    if po is not None:
        out["ocr_classes"] = sorted(n for n in dir(po) if n.endswith("Options") and "Ocr" in n and n != "OcrOptions")
        out["ocr_mode"] = hasattr(po, "OcrMode")
        out["ocr_mode_values"] = [m.value for m in po.OcrMode] if hasattr(po, "OcrMode") else []
        try:
            fields = getattr(po.PdfPipelineOptions, "model_fields", None) or getattr(po.PdfPipelineOptions, "__fields__", {})
            out["pipeline_fields"] = sorted(fields)
        except Exception as exc:  # noqa: BLE001
            out["errors"].append(f"pipeline fields: {exc}")
        for cls_name in ("EasyOcrOptions", "TesseractOcrOptions", "TesseractCliOcrOptions", "RapidOcrOptions"):
            cls = getattr(po, cls_name, None)
            if cls is not None:
                f = getattr(cls, "model_fields", {})
                out.setdefault("ocr_class_fields", {})[cls_name] = {"lang": "lang" in f, "mode": "mode" in f,
                                                                    "force_full_page_ocr": "force_full_page_ocr" in f}
    else:
        out["errors"].append(err)
    bm, err = try_import("docling.datamodel.base_models")
    if bm is not None and hasattr(bm, "InputFormat"):
        out["input_formats"] = [f.value for f in bm.InputFormat]
    acc, _ = try_import("docling.datamodel.accelerator_options")
    if acc is not None and hasattr(acc, "AcceleratorDevice"):
        out["accelerator_devices"] = [d.value for d in acc.AcceleratorDevice]
    torch, err = try_import("torch")
    if torch is not None:
        t: dict = {"version": torch.__version__, "cuda": bool(torch.cuda.is_available())}
        if t["cuda"]:
            t["gpus"] = [{"name": torch.cuda.get_device_name(i),
                          "total_gb": round(torch.cuda.get_device_properties(i).total_memory / 1024 ** 3, 2)}
                         for i in range(torch.cuda.device_count())]
        out["torch"] = t
    else:
        out["torch"] = {"error": err}
    out["tesseract_cli"] = shutil.which("tesseract")
    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
