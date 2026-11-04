"""Интроспекция установленного Docling (запускается в окружении Docling, без зависимостей от программы DocLens).

Возможности определяются во время работы (feature-detection), а не предположениями о версии: один и тот же код
должен переживать разные версии Docling (в 2.143 `force_full_page_ocr` уже заменён на `OcrMode.FULL_PAGE` и т. п.).
Конвертация не выполняется, модели не загружаются, сеть не нужна.
"""
from __future__ import annotations

import importlib
import importlib.metadata as md
import importlib.util
import inspect
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

DISTS = ("docling", "docling-slim", "docling-core", "docling-ibm-models", "docling-parse", "torch", "easyocr",
         "rapidocr", "rapidocr-onnxruntime", "tesserocr", "onnxruntime", "pypdfium2")
# ключ движка → (класс опций в docling.datamodel.pipeline_options, python-пакеты, бинарник)
ENGINES = {
    "auto": ("OcrAutoOptions", (), None),
    "easyocr": ("EasyOcrOptions", ("easyocr",), None),
    "rapidocr": ("RapidOcrOptions", ("rapidocr", "rapidocr_onnxruntime"), None),
    "tesseract": ("TesseractOcrOptions", ("tesserocr",), None),
    "tesseract_cli": ("TesseractCliOcrOptions", (), "tesseract"),
    "ocrmac": ("OcrMacOptions", ("ocrmac",), None),
}
# ISO 639-1 → код Tesseract
TESS_CODES = {"ru": "rus", "en": "eng", "de": "deu", "fr": "fra", "es": "spa", "it": "ita", "uk": "ukr", "pl": "pol",
              "pt": "por", "nl": "nld", "cs": "ces", "tr": "tur", "zh": "chi_sim", "ja": "jpn", "ko": "kor",
              "ar": "ara", "be": "bel", "bg": "bul", "sv": "swe", "fi": "fin", "da": "dan", "el": "ell", "he": "heb"}
# файлы моделей EasyOCR → языки (по группам; приблизительно)
EASY_MODELS = {
    "english_g2": ["en"],
    "latin_g2": ["en", "de", "fr", "es", "it", "pt", "pl", "nl", "cs", "tr", "sv", "fi", "da"],
    "cyrillic_g2": ["ru", "uk", "be", "bg", "mn", "sr"],
    "zh_sim_g2": ["zh"], "japanese_g2": ["ja"], "korean_g2": ["ko"], "arabic_g1": ["ar"],
}
SUBFOLDER_HINTS = {"layout": ("layout",), "tables": ("docling-models", "tableformer"), "easyocr": ("easyocr",), "rapidocr": ("rapidocr",)}


def dist_version(name: str) -> str | None:
    try:
        return md.version(name)
    except md.PackageNotFoundError:
        return None


def has_module(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False


def try_import(name: str):
    try:
        return importlib.import_module(name), None
    except Exception as exc:  # noqa: BLE001
        return None, f"{type(exc).__name__}: {exc}"


def model_fields(cls: Any) -> list[str]:
    fields = getattr(cls, "model_fields", None) or getattr(cls, "__fields__", None) or {}
    return list(fields)


def tesseract_langs(exe: str) -> list[str] | None:
    try:
        r = subprocess.run([exe, "--list-langs"], capture_output=True, text=True, timeout=20, encoding="utf-8", errors="replace")
    except (OSError, subprocess.TimeoutExpired):
        return None
    codes = [ln.strip() for ln in (r.stdout or r.stderr).splitlines()[1:] if ln.strip()]
    back = {v: k for k, v in TESS_CODES.items()}
    return sorted({back.get(c, c) for c in codes if c != "osd"})


def easyocr_langs(artifacts: str | None) -> list[str] | None:
    """Языки EasyOCR по файлам моделей (в папке artifacts/EasyOcr или ~/.EasyOCR/model); None — модели не найдены."""
    dirs = []
    if artifacts:
        dirs += [Path(artifacts) / "EasyOcr", Path(artifacts) / "easyocr"]
    dirs.append(Path.home() / ".EasyOCR" / "model")
    langs: set[str] = set()
    found = False
    for d in dirs:
        if d.is_dir():
            for f in d.glob("*.pth"):
                found = True
                langs.update(EASY_MODELS.get(f.stem, []))
    return sorted(langs) if found else None


def inspect_artifacts(path: str | None, want: dict[str, bool] | None = None) -> dict[str, Any]:
    """Что лежит в папке моделей и чего не хватает для офлайн-работы (раскладка и макет, таблицы, OCR)."""
    want = want or {"layout": True, "tables": True}
    if not path:
        return {"path": None, "exists": False, "folders": [], "found": {}, "missing": []}
    p = Path(path)
    if not p.is_dir():
        return {"path": path, "exists": False, "folders": [], "found": {}, "missing": list(want)}
    folders = sorted(x.name for x in p.iterdir() if x.is_dir())
    low = [f.lower() for f in folders]
    found = {k: any(h in f for f in low for h in hints) for k, hints in SUBFOLDER_HINTS.items()}
    missing = [k for k, need in want.items() if need and not found.get(k)]
    return {"path": path, "exists": True, "folders": folders, "found": found, "missing": missing}


def introspect(artifacts: str | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {"python": sys.version.split()[0], "executable": sys.executable, "errors": [],
                           "dist": {n: dist_version(n) for n in DISTS}}
    conv, err = try_import("docling.document_converter")
    if conv is None:
        out["docling_importable"] = False
        out["errors"].append(err)
        return out
    out["docling_importable"] = True
    try:
        params = list(inspect.signature(conv.DocumentConverter.convert).parameters)
        out["convert_params"] = params
        out["page_range"] = "page_range" in params
    except Exception as exc:  # noqa: BLE001
        out["errors"].append(f"convert: {exc}")
        out["page_range"] = False
    core, err = try_import("docling_core.types.doc.document")
    if core is not None:
        try:
            ex = list(inspect.signature(core.DoclingDocument.export_to_markdown).parameters)
            out["page_no_export"] = "page_no" in ex
            out["page_break_placeholder"] = "page_break_placeholder" in ex
        except Exception as exc:  # noqa: BLE001
            out["errors"].append(f"export: {exc}")
    else:
        out["errors"].append(err)
    po, err = try_import("docling.datamodel.pipeline_options")
    engines: dict[str, dict[str, Any]] = {}
    if po is not None:
        out["pipeline_fields"] = sorted(model_fields(po.PdfPipelineOptions))
        out["ocr_mode_values"] = [m.value for m in po.OcrMode] if hasattr(po, "OcrMode") else []
        out["ocr_language_resolver"] = hasattr(po, "OcrLanguageResolver")
        out["table_modes"] = [m.value for m in po.TableFormerMode] if hasattr(po, "TableFormerMode") else []
        for key, (cls_name, pkgs, binary) in ENGINES.items():
            cls = getattr(po, cls_name, None)
            if cls is None:
                continue
            pkg_ok = (not pkgs) or any(has_module(x) for x in pkgs)
            bin_path = shutil.which(binary) if binary else None
            usable = pkg_ok and (binary is None or bin_path is not None) and (key != "ocrmac" or sys.platform == "darwin")
            fields = model_fields(cls)
            engines[key] = {"class": cls_name, "usable": bool(usable), "binary": bin_path,
                            "has_mode": "mode" in fields, "has_lang": "lang" in fields,
                            "has_force_full_page_ocr": "force_full_page_ocr" in fields}
        if "easyocr" in engines:
            engines["easyocr"]["langs"] = easyocr_langs(artifacts)
        if "tesseract_cli" in engines and engines["tesseract_cli"]["binary"]:
            engines["tesseract_cli"]["langs"] = tesseract_langs(engines["tesseract_cli"]["binary"])
    else:
        out["errors"].append(err)
    out["ocr_engines"] = engines
    bm, _ = try_import("docling.datamodel.base_models")
    if bm is not None and hasattr(bm, "InputFormat"):
        out["input_formats"] = [f.value for f in bm.InputFormat]
    acc, _ = try_import("docling.datamodel.accelerator_options")
    if acc is None:
        acc = po
    if acc is not None and hasattr(acc, "AcceleratorDevice"):
        out["accelerator_devices"] = [d.value for d in acc.AcceleratorDevice]
    torch, err = try_import("torch")
    if torch is not None:
        t: dict[str, Any] = {"version": torch.__version__, "cuda": bool(torch.cuda.is_available())}
        if t["cuda"]:
            t["gpus"] = [{"name": torch.cuda.get_device_name(i),
                          "total_gb": round(torch.cuda.get_device_properties(i).total_memory / 1024 ** 3, 2)}
                         for i in range(torch.cuda.device_count())]
        out["torch"] = t
    else:
        out["torch"] = {"error": err}
    out["artifacts"] = inspect_artifacts(artifacts)
    out["offline_env"] = {"HF_HUB_OFFLINE": os.environ.get("HF_HUB_OFFLINE"),
                          "TRANSFORMERS_OFFLINE": os.environ.get("TRANSFORMERS_OFFLINE")}
    return out


def check_items(info: dict[str, Any], want: dict[str, bool] | None = None) -> list[dict[str, Any]]:
    """Чек-лист установки (п. 6.1): [{id, status: ok|warn|fail, value, data}]."""
    items: list[dict[str, Any]] = []

    def add(i: str, status: str, value: Any = None, **data: Any) -> None:
        items.append({"id": i, "status": status, "value": value, "data": data})

    add("python", "ok", info["python"], executable=info.get("executable"))
    if not info.get("docling_importable"):
        add("docling", "fail", None, errors=info.get("errors", []))
        return items
    d = info["dist"]
    add("docling", "ok", d.get("docling") or d.get("docling-slim"), dist={k: v for k, v in d.items() if v})
    t = info.get("torch", {})
    if t.get("error"):
        add("torch", "warn", None, error=t["error"])
        add("cuda", "warn", None)
    else:
        add("torch", "ok", t["version"])
        add("cuda", "ok" if t.get("cuda") else "warn", t.get("gpus") or None)
    art = info.get("artifacts") or {}
    if not art.get("path"):
        add("artifacts", "warn", None, reason="not_set")
    elif not art.get("exists"):
        add("artifacts", "fail", art["path"], reason="not_found")
    elif art.get("missing"):
        add("artifacts", "fail", art["path"], reason="incomplete", missing=art["missing"], folders=art["folders"])
    else:
        add("artifacts", "ok", art["path"], folders=art["folders"])
    for key, e in info.get("ocr_engines", {}).items():
        if key == "auto":
            continue
        add(f"ocr:{key}", "ok" if e["usable"] else "warn", e.get("binary") or e["class"], langs=e.get("langs"),
            usable=e["usable"])
    add("formats", "ok", info.get("input_formats") or [])
    add("page_range", "ok" if info.get("page_range") else "warn", info.get("convert_params"))
    add("page_no", "ok" if info.get("page_no_export") else "warn", None,
        placeholder=bool(info.get("page_break_placeholder")))
    off = info.get("offline_env", {})
    add("offline", "ok" if off.get("HF_HUB_OFFLINE") == "1" else "warn", off)
    return items
