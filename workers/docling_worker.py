#!/usr/bin/env python3
"""Воркер Docling: сервер команд по stdin/stdout (JSON-lines), приложение E ТЗ.

Запускается интерпретатором из окружения Docling (путь задаётся в настройках DocLens); Docling и torch в процесс
сервера DocLens не импортируются. Протокол: команда → событие(я).

  {"cmd":"check","artifacts_path":"…"}                         → check_result
  {"cmd":"init","options":{…}}                                   → initialized
  {"cmd":"trial"}                                                → trial_result   (создать конвертер и загрузить модели офлайн)
  {"cmd":"count_pages","path":"…"}                               → pages_counted
  {"cmd":"convert","id":…,"path":…,"pages":[a,b]|null,
        "options_override":{…}|null,"extra_out":{"json":"путь",…}} → converted | error
  {"cmd":"shutdown"}

stdout используется ТОЛЬКО для JSON-строк: всё, что печатают библиотеки, уходит в stderr.
Запуск `docling_worker.py --check [--artifacts ПАПКА]` печатает результат чек-листа и выходит.
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import time
import traceback
from pathlib import Path
from typing import Any

# --- протокол: настоящий stdout запоминаем, а sys.stdout отдаём stderr, чтобы чужие print не ломали JSON-линии
_OUT = sys.stdout
for _s in (sys.stdin, _OUT, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass
sys.stdout = sys.stderr
sys.path.insert(0, str(Path(__file__).resolve().parent))

import docling_introspect as intro  # noqa: E402

PLACEHOLDER = "\n\n<<<PAGEBREAK>>>\n\n"
ENGINE_LANG_CODES = intro.TESS_CODES

STATE: dict[str, Any] = {"converter": None, "options": None, "caps": {}, "alt": {}, "applied": {}, "ignored": {}}


def send(obj: dict[str, Any]) -> None:
    _OUT.write(json.dumps(obj, ensure_ascii=False) + "\n")
    _OUT.flush()


def log(level: str, message: str) -> None:
    send({"type": "log", "level": level, "message": message})
    print(f"[docling_worker] {level}: {message}", file=sys.stderr, flush=True)


# ----------------------------------- сборка опций Docling -----------------------------------
def engine_langs(engine: str, langs: list[str], resolver: bool) -> list[str]:
    """Коды языков в формате движка. EasyOCR — ISO 639-1 (zh → ch_sim), Tesseract — 3-буквенные, остальные — `iso:xx`
    (если Docling умеет канонизировать языки), иначе как есть."""
    if engine == "easyocr":
        return ["ch_sim" if x == "zh" else x for x in langs]
    if engine in ("tesseract", "tesseract_cli"):
        return [ENGINE_LANG_CODES.get(x, x) for x in langs]
    if resolver:
        return [x if x.startswith("iso:") else f"iso:{x}" for x in langs]
    return list(langs)


def build_pipeline_options(opts: dict[str, Any], artifacts_path: str | None) -> tuple[Any, dict[str, Any], dict[str, str]]:
    """Опции пользователя → PdfPipelineOptions установленной версии. Возвращает (опции, применено, проигнорировано)."""
    import importlib
    po = importlib.import_module("docling.datamodel.pipeline_options")
    fields = set(intro.model_fields(po.PdfPipelineOptions)) or None
    kwargs: dict[str, Any] = {}
    applied: dict[str, Any] = {}
    ignored: dict[str, str] = {}

    def setf(field: str, value: Any, key: str) -> None:
        if fields is None or field in fields:
            kwargs[field] = value
            applied[key] = value if isinstance(value, (bool, int, float, str, type(None))) else type(value).__name__
        else:
            ignored[key] = "field_missing"

    if artifacts_path:
        setf("artifacts_path", artifacts_path, "artifacts_path")
    setf("do_ocr", bool(opts.get("do_ocr", True)), "do_ocr")
    engine = opts.get("ocr_engine", "easyocr")
    cls_name = intro.ENGINES.get(engine, (None,))[0]
    cls = getattr(po, cls_name, None) if cls_name else None
    if opts.get("do_ocr", True):
        if cls is None:
            ignored["ocr_engine"] = "class_missing"
        else:
            cf = set(intro.model_fields(cls))
            kw: dict[str, Any] = {}
            if "lang" in cf and opts.get("ocr_langs"):
                kw["lang"] = engine_langs(engine, list(opts["ocr_langs"]), hasattr(po, "OcrLanguageResolver"))
            if opts.get("force_full_page_ocr"):
                if "mode" in cf and hasattr(po, "OcrMode"):
                    kw["mode"] = po.OcrMode.FULL_PAGE          # новые версии: force_full_page_ocr устарел
                elif "force_full_page_ocr" in cf:
                    kw["force_full_page_ocr"] = True            # старые версии
                else:
                    ignored["force_full_page_ocr"] = "field_missing"
            if "use_gpu" in cf and opts.get("device") in ("cpu", "cuda"):
                kw["use_gpu"] = opts["device"] == "cuda"
            try:
                setf("ocr_options", cls(**kw), "ocr_options")
                applied["ocr_engine"] = engine
                applied["ocr_langs"] = kw.get("lang")
                if opts.get("force_full_page_ocr") and "force_full_page_ocr" not in ignored:
                    applied["force_full_page_ocr"] = True
            except Exception as exc:  # noqa: BLE001 — например, язык, которого нет у движка (Docling не подменяет молча)
                ignored["ocr_options"] = f"{type(exc).__name__}: {exc}"
    # ускоритель
    acc_mod = None
    for name in ("docling.datamodel.accelerator_options", "docling.datamodel.pipeline_options"):
        try:
            m = importlib.import_module(name)
            if hasattr(m, "AcceleratorOptions"):
                acc_mod = m
                break
        except Exception:  # noqa: BLE001
            continue
    if acc_mod is not None:
        try:
            akw: dict[str, Any] = {"device": getattr(acc_mod.AcceleratorDevice, str(opts.get("device", "auto")).upper())}
            if opts.get("num_threads"):
                akw["num_threads"] = int(opts["num_threads"])
            setf("accelerator_options", acc_mod.AcceleratorOptions(**akw), "device")
            if opts.get("num_threads"):
                applied["num_threads"] = int(opts["num_threads"])
        except Exception as exc:  # noqa: BLE001
            ignored["device"] = f"{type(exc).__name__}: {exc}"
    else:
        ignored["device"] = "class_missing"
    # таблицы
    setf("do_table_structure", bool(opts.get("do_tables", True)), "do_tables")
    if opts.get("do_tables", True) and hasattr(po, "TableFormerMode"):
        try:
            mode = getattr(po.TableFormerMode, str(opts.get("table_mode", "accurate")).upper())
            tso = getattr(po.PdfPipelineOptions, "model_fields", {}).get("table_structure_options")
            tcls = getattr(po, "TableStructureOptions", None)
            if tcls is not None:
                setf("table_structure_options", tcls(mode=mode), "table_mode")
        except Exception as exc:  # noqa: BLE001
            ignored["table_mode"] = f"{type(exc).__name__}: {exc}"
    for key, field in (("do_formulas", "do_formula_enrichment"), ("do_code", "do_code_enrichment"),
                       ("do_picture_classification", "do_picture_classification"),
                       ("do_picture_description", "do_picture_description")):
        if opts.get(key):
            setf(field, True, key)
    setf("images_scale", float(opts.get("images_scale", 1.0)), "images_scale")
    if opts.get("generate_page_images"):
        setf("generate_page_images", True, "generate_page_images")
    if opts.get("document_timeout"):
        setf("document_timeout", float(opts["document_timeout"]), "document_timeout")
    return po.PdfPipelineOptions(**kwargs), applied, ignored


def build_converter(opts: dict[str, Any], artifacts_path: str | None) -> tuple[Any, dict[str, Any], dict[str, str]]:
    from docling.datamodel.base_models import InputFormat
    import docling.document_converter as dc
    from docling.document_converter import DocumentConverter, PdfFormatOption
    popts, applied, ignored = build_pipeline_options(opts, artifacts_path)
    fmt = {InputFormat.PDF: PdfFormatOption(pipeline_options=popts)}
    if hasattr(InputFormat, "IMAGE"):
        # OCR должен работать и для картинок. Новые версии Docling требуют для них ImageFormatOption
        # (PdfFormatOption даёт DeprecationWarning о подмене бэкенда), старые — только PdfFormatOption.
        fmt[InputFormat.IMAGE] = getattr(dc, "ImageFormatOption", PdfFormatOption)(pipeline_options=popts)
    return DocumentConverter(format_options=fmt), applied, ignored


def capabilities() -> dict[str, Any]:
    info = STATE.setdefault("info", None) or intro.introspect(STATE.get("artifacts"))
    STATE["info"] = info
    return {"page_range": bool(info.get("page_range")), "page_no_export": bool(info.get("page_no_export")),
            "page_break_placeholder": bool(info.get("page_break_placeholder")),
            "ocr_engines": [k for k, e in info.get("ocr_engines", {}).items() if e.get("usable")],
            "formats": info.get("input_formats", []), "version": info["dist"].get("docling") or info["dist"].get("docling-slim"),
            "pipeline_fields": info.get("pipeline_fields", []), "accelerator_devices": info.get("accelerator_devices", []),
            "table_modes": info.get("table_modes", []), "ocr_mode_values": info.get("ocr_mode_values", []),
            "ocr_langs": {k: e.get("langs") for k, e in info.get("ocr_engines", {}).items() if e.get("langs") is not None},
            "torch": info.get("torch"), "dist": info.get("dist")}


# ------------------------------------------ команды ------------------------------------------
def handle_check(msg: dict[str, Any]) -> None:
    STATE["artifacts"] = msg.get("artifacts_path") or STATE.get("artifacts")
    info = intro.introspect(STATE["artifacts"])
    STATE["info"] = info
    send({"type": "check_result", "items": intro.check_items(info, msg.get("want")), "info": info})


def handle_init(msg: dict[str, Any]) -> None:
    opts = msg.get("options") or {}
    STATE["artifacts"] = opts.get("artifacts_path") or STATE.get("artifacts")
    t0 = time.time()
    conv, applied, ignored = build_converter(opts, opts.get("artifacts_path"))
    STATE.update(converter=conv, options=opts, alt={}, applied=applied, ignored=ignored)
    caps = capabilities()
    send({"type": "initialized", "capabilities": caps, "applied_options": applied, "ignored_options": ignored,
          "seconds": round(time.time() - t0, 2)})


def handle_trial(msg: dict[str, Any]) -> None:
    """Пробная инициализация: создать конвертер и ЗАГРУЗИТЬ модели (в офлайн-режиме, если он включён)."""
    if STATE["converter"] is None:
        handle_init({"options": msg.get("options") or {}})
    from docling.datamodel.base_models import InputFormat
    conv = STATE["converter"]
    t0 = time.time()
    try:
        if hasattr(conv, "initialize_pipeline"):
            conv.initialize_pipeline(InputFormat.PDF)
            send({"type": "trial_result", "ok": True, "seconds": round(time.time() - t0, 1), "method": "initialize_pipeline"})
        else:
            send({"type": "trial_result", "ok": True, "seconds": round(time.time() - t0, 1), "method": "constructor_only",
                  "note": "initialize_pipeline недоступен в этой версии: модели загрузятся при первой конвертации"})
    except Exception as exc:  # noqa: BLE001
        send({"type": "trial_result", "ok": False, "error": f"{type(exc).__name__}: {exc}", "traceback": traceback.format_exc(),
              "offline": os.environ.get("HF_HUB_OFFLINE") == "1", "seconds": round(time.time() - t0, 1)})


def count_pages(path: str) -> int | None:
    if path.lower().endswith(".pdf"):
        try:
            import pypdfium2 as pdfium
            pdf = pdfium.PdfDocument(path)
            try:
                return len(pdf)
            finally:
                pdf.close()
        except Exception:  # noqa: BLE001
            return None
    return None


def handle_count(msg: dict[str, Any]) -> None:
    send({"type": "pages_counted", "path": msg.get("path"), "pages": count_pages(msg.get("path", ""))})


def converter_for(override: dict[str, Any] | None) -> Any:
    if not override:
        return STATE["converter"]
    merged = {**(STATE["options"] or {}), **override}
    key = hashlib.sha1(json.dumps(merged, sort_keys=True, default=str).encode()).hexdigest()
    if key not in STATE["alt"]:
        STATE["alt"][key] = build_converter(merged, merged.get("artifacts_path"))[0]
    return STATE["alt"][key]


def export_pages(doc: Any, page_lo: int | None, page_hi: int | None) -> tuple[dict[str, str], bool, list[str]]:
    """Markdown по страницам с оригинальной нумерацией. Возвращает (страницы, постраничность, заметки).

    Порядок как в convert_folder.py: `export_to_markdown(page_no=p)`; если версия не понимает `page_no` (TypeError) —
    запасной путь через `page_break_placeholder`, где номера страниц могут сбиться на пустых страницах.
    """
    notes: list[str] = []
    page_keys = sorted(int(k) for k in getattr(doc, "pages", {}) or {})
    if page_lo is not None:
        page_keys = [p for p in page_keys if page_lo <= p <= page_hi]
    if not page_keys:
        # нет постраничной информации (docx, html и т. п.): документ целиком без маркеров страниц
        return {"1": (doc.export_to_markdown() or "").strip()}, False, notes
    out: dict[str, str] = {}
    try:
        for p in page_keys:
            out[str(p)] = (doc.export_to_markdown(page_no=p) or "").strip()
    except TypeError:
        notes.append("no_page_no")
        raw = doc.export_to_markdown(page_break_placeholder=PLACEHOLDER)
        start = page_keys[0]
        out = {str(start + i): chunk.strip() for i, chunk in enumerate(raw.split(PLACEHOLDER))}
    return out, True, notes


def handle_convert(msg: dict[str, Any]) -> None:
    cid, path = msg.get("id"), msg.get("path", "")
    pages = msg.get("pages")
    t0 = time.time()
    try:
        if STATE["converter"] is None:
            raise RuntimeError("converter is not initialized (send init first)")
        conv = converter_for(msg.get("options_override"))
        kwargs: dict[str, Any] = {}
        use_range = bool(pages) and bool(STATE["caps"].get("page_range", STATE.get("info", {}).get("page_range", True)))
        if use_range:
            kwargs["page_range"] = (int(pages[0]), int(pages[1]))
        res = conv.convert(str(path), **kwargs)
        status = str(getattr(res, "status", "")).lower()
        if "failure" in status and "partial" not in status:
            raise RuntimeError(f"conversion failed: {getattr(res, 'status', '')} {getattr(res, 'errors', '')}")
        doc = res.document
        lo, hi = (int(pages[0]), int(pages[1])) if use_range else (None, None)
        md, paginated, notes = export_pages(doc, lo, hi)
        total = getattr(getattr(res, "input", None), "page_count", None)
        chars = {k: len(v) for k, v in md.items()}
        extra = {}
        for fmt, target in (msg.get("extra_out") or {}).items():
            try:
                writer = {"json": lambda d: json.dumps(d.export_to_dict(), ensure_ascii=False),
                          "html": lambda d: d.export_to_html(), "text": lambda d: d.export_to_text(),
                          "doctags": lambda d: d.export_to_document_tokens()}[fmt]
                Path(target).write_text(writer(doc), encoding="utf-8")
                extra[fmt] = target
            except Exception as exc:  # noqa: BLE001
                notes.append(f"extra_{fmt}_failed:{type(exc).__name__}")
        garbage = {k: _garbage(v) for k, v in md.items()}
        send({"type": "converted", "id": cid, "pages": [lo, hi] if use_range else None, "total_pages": total,
              "paginated": paginated, "markdown_by_page": md, "seconds": round(time.time() - t0, 3),
              "stats": {"chars_by_page": chars, "garbage_by_page": garbage}, "extra": extra, "notes": notes})
    except Exception as exc:  # noqa: BLE001
        send({"type": "error", "id": cid, "message": f"{type(exc).__name__}: {exc}", "traceback": traceback.format_exc()})


def _garbage(text: str) -> float:
    if not text:
        return 0.0
    bad = text.count("�") + sum(1 for c in text if (ord(c) < 32 and c not in "\n\r\t") or 0xE000 <= ord(c) <= 0xF8FF)
    return round(bad / len(text), 4)


def main() -> int:
    if "--check" in sys.argv:
        art = sys.argv[sys.argv.index("--artifacts") + 1] if "--artifacts" in sys.argv else None
        info = intro.introspect(art)
        _OUT.write(json.dumps({"items": intro.check_items(info), "info": info}, ensure_ascii=False) + "\n")
        return 0
    send({"type": "hello", "versions": {"python": sys.version.split()[0], "worker": "1",
                                        "docling": intro.dist_version("docling") or intro.dist_version("docling-slim")}})
    handlers = {"check": handle_check, "init": handle_init, "trial": handle_trial, "count_pages": handle_count,
                "convert": handle_convert}
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            log("error", f"bad json: {line[:80]}")
            continue
        cmd = msg.get("cmd")
        if cmd == "shutdown":
            return 0
        fn = handlers.get(cmd)
        if fn is None:
            log("warn", f"unknown cmd: {cmd}")
            continue
        try:
            fn(msg)
        except Exception as exc:  # noqa: BLE001
            send({"type": "error", "id": msg.get("id"), "cmd": cmd, "message": f"{type(exc).__name__}: {exc}",
                  "traceback": traceback.format_exc()})
    return 0


if __name__ == "__main__":
    sys.exit(main())
