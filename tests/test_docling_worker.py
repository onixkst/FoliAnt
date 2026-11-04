"""Настоящий workers/docling_worker.py: на заглушках пакета docling (разные «версии») и — если задан — на реальном docling-slim."""
from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest

from conftest import ROOT

WORKER = ROOT / "workers" / "docling_worker.py"
PDF = str(ROOT / "tests" / "data" / "pdf" / "ru_manual.pdf")

STUB_FILES = {
    "docling_core/__init__.py": "",
    "docling_core/types/__init__.py": "",
    "docling_core/types/doc/__init__.py": "",
    "docling_core/types/doc/document.py": '''
import os
class DoclingDocument:
    if os.environ.get("STUB_API", "new") == "new":
        def export_to_markdown(self, from_element=0, page_no=None, page_break_placeholder=None): ...
    else:
        def export_to_markdown(self, from_element=0, page_break_placeholder=None): ...
''',
    "docling/__init__.py": "",
    "docling/datamodel/__init__.py": "",
    "docling/datamodel/base_models.py": "from enum import Enum\nclass InputFormat(str, Enum):\n    PDF='pdf'\n    IMAGE='image'\n    DOCX='docx'\n",
    "docling/datamodel/accelerator_options.py": '''
from enum import Enum
class AcceleratorDevice(str, Enum):
    AUTO = "auto"
    CPU = "cpu"
    CUDA = "cuda"
class AcceleratorOptions:
    model_fields = {"device": 1, "num_threads": 1}
    def __init__(self, device=None, num_threads=4): self.device, self.num_threads = device, num_threads
''',
    "docling/datamodel/pipeline_options.py": '''
import os
from enum import Enum
NEW = os.environ.get("STUB_API", "new") == "new"
class TableFormerMode(str, Enum):
    FAST = "fast"
    ACCURATE = "accurate"
class TableStructureOptions:
    model_fields = {"mode": 1}
    def __init__(self, mode=None): self.mode = mode
class _Ocr:
    def __init__(self, **kw):
        bad = [x for x in kw.get("lang", []) if x == "BAD"]
        if bad: raise ValueError("language BAD has no model")
        self.kw = kw
class EasyOcrOptions(_Ocr):
    model_fields = {"lang": 1, "mode": 1, "use_gpu": 1} if NEW else {"lang": 1, "force_full_page_ocr": 1, "use_gpu": 1}
class TesseractCliOcrOptions(_Ocr):
    model_fields = {"lang": 1, "mode": 1} if NEW else {"lang": 1, "force_full_page_ocr": 1}
class RapidOcrOptions(_Ocr):
    model_fields = {"lang": 1, "mode": 1}
class OcrAutoOptions(_Ocr):
    model_fields = {"lang": 1, "mode": 1}
if NEW:
    class OcrMode(str, Enum):
        FULL_PAGE = "full_page"
        DEFAULT = "default"
    class OcrLanguageResolver: pass
class PdfPipelineOptions:
    model_fields = {k: 1 for k in ("do_ocr", "ocr_options", "accelerator_options", "do_table_structure", "table_structure_options",
        "do_formula_enrichment", "do_code_enrichment", "images_scale", "artifacts_path", "document_timeout")}
    def __init__(self, **kw):
        for k, v in kw.items():
            assert k in self.model_fields, k
        self.kw = kw
''',
    "docling/document_converter.py": '''
import os, sys
NEW = os.environ.get("STUB_API", "new") == "new"
class PdfFormatOption:
    def __init__(self, pipeline_options=None): self.pipeline_options = pipeline_options
class _Doc:
    def __init__(self, pages, whole): self.pages = {p: object() for p in pages}; self.whole = whole
    def export_to_markdown(self, page_no=None, page_break_placeholder=None):
        if page_no is not None:
            if not NEW and "OLDEXPORT" in os.environ: raise TypeError("unexpected keyword page_no")
            print("noise printed by a library", file=sys.stdout)              # чужой print не должен испортить протокол
            return "" if page_no == int(os.environ.get("STUB_EMPTY", "-1")) else f"Text of page {page_no}"
        if page_break_placeholder is not None:
            return page_break_placeholder.join(f"Chunk {p}" if p != 2 else "" for p in self.pages)
        return self.whole
    def export_to_dict(self): return {"pages": len(self.pages)}
    def export_to_html(self): return "<p>x</p>"
    def export_to_text(self): return "x"
    def export_to_document_tokens(self): return "<doctag/>"
class _Input:
    page_count = 5
class _Res:
    def __init__(self, doc): self.document, self.status, self.input = doc, "ConversionStatus.SUCCESS", _Input()
class DocumentConverter:
    def __init__(self, format_options=None): self.format_options = format_options
    if NEW:
        def convert(self, source, headers=None, raises_on_error=True, page_range=(1, 10**9)):
            if str(source).endswith(".docx"): return _Res(_Doc([], "whole docx text"))
            lo, hi = page_range
            return _Res(_Doc([p for p in range(1, 6) if lo <= p <= hi], "whole"))
    else:
        def convert(self, source, headers=None, raises_on_error=True):
            return _Res(_Doc(range(1, 6), "whole"))
''',
}


@pytest.fixture
def stub(tmp_path):
    root = tmp_path / "stubpkg"
    for rel, text in STUB_FILES.items():
        f = root / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text, encoding="utf-8")
    return root


class Proc:
    def __init__(self, pythonpath, **env):
        self.p = subprocess.Popen([sys.executable, str(WORKER)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, text=True, encoding="utf-8",
                                  env={**os.environ, "PYTHONPATH": str(pythonpath), "PYTHONUTF8": "1", **env})
        self.hello = self.recv()

    def send(self, **msg):
        self.p.stdin.write(json.dumps(msg, ensure_ascii=False) + "\n")
        self.p.stdin.flush()

    def recv(self):
        line = self.p.stdout.readline()
        assert line, self.p.stderr.read()
        return json.loads(line)                       # любая не-JSON строка в stdout — ошибка протокола

    def rpc(self, **msg):
        self.send(**msg)
        return self.recv()

    def close(self):
        self.send(cmd="shutdown")
        self.p.wait(timeout=10)
        return self.p.stderr.read()


def test_modern_api_page_range_and_page_no(stub):
    w = Proc(stub)
    assert w.hello["type"] == "hello"
    init = w.rpc(cmd="init", options={"do_ocr": True, "ocr_engine": "easyocr", "ocr_langs": ["ru", "en"], "device": "cpu",
                                       "num_threads": 4, "do_tables": True, "table_mode": "fast", "images_scale": 1.5})
    assert init["type"] == "initialized" and init["ignored_options"] == {} and init["capabilities"]["page_range"]
    assert init["capabilities"]["page_no_export"] and "pdf" in init["capabilities"]["formats"]
    assert init["applied_options"]["ocr_langs"] == ["ru", "en"] and init["applied_options"]["images_scale"] == 1.5
    r = w.rpc(cmd="convert", id="1", path=PDF, pages=[2, 3])
    assert r["type"] == "converted" and r["pages"] == [2, 3] and r["paginated"] is True and r["total_pages"] == 5
    assert r["markdown_by_page"] == {"2": "Text of page 2", "3": "Text of page 3"}                  # оригинальная нумерация страниц
    assert r["stats"]["chars_by_page"] == {"2": 14, "3": 14}
    assert "noise printed by a library" in w.close()                                              # чужой print ушёл в stderr, не в протокол


def test_empty_page_is_reported_with_zero_chars(stub):
    w = Proc(stub, STUB_EMPTY="3")
    w.rpc(cmd="init", options={})
    r = w.rpc(cmd="convert", id="1", path=PDF, pages=[2, 4])
    assert r["markdown_by_page"]["3"] == "" and r["stats"]["chars_by_page"]["3"] == 0
    w.close()


def test_whole_document_without_pages_argument(stub):
    w = Proc(stub)
    w.rpc(cmd="init", options={})
    r = w.rpc(cmd="convert", id="1", path=PDF, pages=None)
    assert r["pages"] is None and sorted(map(int, r["markdown_by_page"])) == [1, 2, 3, 4, 5]
    w.close()


def test_old_docling_without_page_range_and_page_no(stub):
    """Версия без `page_range` и без `page_no` у экспорта: запасной путь из convert_folder.py через page_break_placeholder."""
    w = Proc(stub, STUB_API="old", OLDEXPORT="1")
    init = w.rpc(cmd="init", options={"do_ocr": True, "ocr_engine": "easyocr", "force_full_page_ocr": True})
    assert init["capabilities"]["page_range"] is False and init["applied_options"]["force_full_page_ocr"] is True
    r = w.rpc(cmd="convert", id="1", path=PDF, pages=[2, 3])           # диапазон не поддерживается → целиком (1–5)
    assert r["pages"] is None and "no_page_no" in r["notes"] and sorted(map(int, r["markdown_by_page"])) == [1, 2, 3, 4, 5]
    assert r["markdown_by_page"]["2"] == "" and r["markdown_by_page"]["1"] == "Chunk 1"
    w.close()


def test_non_paginated_document_has_single_unmarked_block(stub):
    w = Proc(stub)
    w.rpc(cmd="init", options={})
    r = w.rpc(cmd="convert", id="d", path=str(stub / "x.docx"), pages=None)
    assert r["paginated"] is False and r["markdown_by_page"] == {"1": "whole docx text"}
    w.close()


def test_force_full_page_ocr_uses_mode_in_new_and_attribute_in_old_versions(stub, tmp_path):
    opts = {"do_ocr": True, "ocr_engine": "easyocr", "force_full_page_ocr": True, "ocr_langs": ["ru"]}
    new = Proc(stub)
    a = new.rpc(cmd="init", options=opts)
    assert a["ignored_options"] == {} and a["applied_options"]["force_full_page_ocr"] is True
    new.close()
    old = Proc(stub, STUB_API="old")
    b = old.rpc(cmd="init", options=opts)
    assert b["ignored_options"] == {} and b["applied_options"]["force_full_page_ocr"] is True
    old.close()


def test_engine_language_codes_per_engine(stub):
    w = Proc(stub)
    langs = lambda engine, ls: w.rpc(cmd="init", options={"ocr_engine": engine, "ocr_langs": ls})["applied_options"]["ocr_langs"]   # noqa: E731
    assert langs("easyocr", ["ru", "en", "zh"]) == ["ru", "en", "ch_sim"]
    assert langs("tesseract_cli", ["ru", "en", "de"]) == ["rus", "eng", "deu"]
    assert langs("rapidocr", ["ru"]) == ["iso:ru"] and langs("auto", ["en"]) == ["iso:en"]
    w.close()


def test_unsupported_options_are_reported_not_fatal(stub):
    (stub / "docling/datamodel/pipeline_options.py").write_text(
        (stub / "docling/datamodel/pipeline_options.py").read_text().replace('"do_formula_enrichment", ', "").replace('"images_scale", ', ""), encoding="utf-8")
    w = Proc(stub)
    init = w.rpc(cmd="init", options={"do_formulas": True, "images_scale": 2.0, "do_ocr": True})
    assert init["type"] == "initialized" and init["ignored_options"] == {"do_formulas": "field_missing", "images_scale": "field_missing"}
    assert "do_ocr" in init["applied_options"]
    w.close()


def test_bad_language_is_an_ignored_option_not_a_crash(stub):
    w = Proc(stub)
    init = w.rpc(cmd="init", options={"ocr_engine": "easyocr", "ocr_langs": ["BAD"]})
    assert init["type"] == "initialized" and "ocr_options" in init["ignored_options"] and "BAD" in init["ignored_options"]["ocr_options"]
    w.close()


def test_extra_output_formats_are_written_by_the_worker(stub, tmp_path):
    w = Proc(stub)
    w.rpc(cmd="init", options={})
    r = w.rpc(cmd="convert", id="1", path=PDF, pages=None, extra_out={"json": str(tmp_path / "o.json"), "html": str(tmp_path / "o.html"),
                                                                      "text": str(tmp_path / "o.txt"), "doctags": str(tmp_path / "o.dt")})
    assert set(r["extra"]) == {"json", "html", "text", "doctags"} and json.loads((tmp_path / "o.json").read_text()) == {"pages": 5}
    w.close()


def test_convert_before_init_and_conversion_error_are_error_events(stub):
    w = Proc(stub)
    e = w.rpc(cmd="convert", id="9", path=PDF)
    assert e["type"] == "error" and e["id"] == "9" and "not initialized" in e["message"]
    w.rpc(cmd="init", options={})
    pc = w.rpc(cmd="count_pages", path=PDF)
    assert pc["type"] == "pages_counted" and pc["pages"] in (6, None)          # pypdfium2 в окружении Docling обязателен; в тесте его может не быть
    w.close()


def test_check_command_and_cli_flag(stub, tmp_path):
    art = tmp_path / "models"
    for d in ("docling-project--docling-layout-heron", "docling-project--docling-models", "EasyOcr"):
        (art / d).mkdir(parents=True)
    (art / "EasyOcr" / "cyrillic_g2.pth").write_text("x")
    (art / "EasyOcr" / "english_g2.pth").write_text("x")
    w = Proc(stub)
    ev = w.rpc(cmd="check", artifacts_path=str(art))
    items = {i["id"]: i for i in ev["items"]}
    assert items["python"]["status"] == "ok" and items["artifacts"]["status"] == "ok"
    assert items["docling"]["status"] == "ok" and items["page_range"]["status"] == "ok"
    w.close()
    out = subprocess.run([sys.executable, str(WORKER), "--check", "--artifacts", str(art)], capture_output=True, text=True,
                         encoding="utf-8", env={**os.environ, "PYTHONPATH": str(stub)}, timeout=60)
    data = json.loads(out.stdout.strip().splitlines()[-1])
    ids = {i["id"]: i for i in data["items"]}
    assert ids["python"]["status"] == "ok" and ids["artifacts"]["status"] == "ok" and ids["page_range"]["status"] == "ok"
    langs = data["info"]["ocr_engines"]["easyocr"]["langs"]
    assert "ru" in langs and "en" in langs and "zh" not in langs                  # языки EasyOCR — по файлам моделей в папке


def test_check_without_docling_reports_fail(tmp_path):
    out = subprocess.run([sys.executable, str(WORKER), "--check"], capture_output=True, text=True, encoding="utf-8",
                         env={**os.environ, "PYTHONPATH": str(tmp_path)}, timeout=60)
    data = json.loads(out.stdout.strip().splitlines()[-1])
    assert [i["status"] for i in data["items"] if i["id"] == "docling"] == ["fail"]


def test_inspect_artifacts_reports_missing_parts(tmp_path):
    sys.path.insert(0, str(ROOT / "workers"))
    import docling_introspect as intro
    a = tmp_path / "m"
    (a / "docling-project--docling-layout-heron").mkdir(parents=True)
    r = intro.inspect_artifacts(str(a), {"layout": True, "tables": True})
    assert r["exists"] and r["found"]["layout"] and not r["found"]["tables"] and r["missing"] == ["tables"]
    assert intro.inspect_artifacts(str(tmp_path / "nope"))["exists"] is False and intro.inspect_artifacts(None)["path"] is None
    assert intro.TESS_CODES["ru"] == "rus"


# ---- проверка на настоящем docling-slim (в облаке: окружение со ссылками на заглушки torch; на ПК — окружение Docling) ----
REAL_PY = os.environ.get("DOCLING_REAL_PY")


@pytest.mark.skipif(not REAL_PY, reason="нужен DOCLING_REAL_PY (python с docling-slim)")
def test_real_docling_options_and_capabilities():
    env = {**os.environ, "PYTHONUTF8": "1"}
    if os.environ.get("DOCLING_REAL_STUBS", "1") == "1":                      # без torch в облаке: заглушки тяжёлых пакетов
        env["PYTHONPATH"] = str(ROOT / "tests" / "helpers" / "heavy_stubs")
    p = subprocess.Popen([REAL_PY, str(WORKER)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                         encoding="utf-8", env=env)
    rpc = lambda **m: (p.stdin.write(json.dumps(m) + "\n"), p.stdin.flush(), json.loads(p.stdout.readline()))[2]   # noqa: E731
    assert json.loads(p.stdout.readline())["type"] == "hello"
    opts = {"do_ocr": True, "ocr_engine": "easyocr", "ocr_langs": ["ru", "en"], "force_full_page_ocr": True, "device": "cuda",
            "num_threads": 6, "do_tables": True, "table_mode": "accurate", "do_formulas": True, "images_scale": 1.5,
            "document_timeout": 120}
    init = rpc(cmd="init", options=opts)
    assert init["type"] == "initialized", init
    assert init["ignored_options"] == {} and init["capabilities"]["page_range"] and init["capabilities"]["page_no_export"]
    assert init["applied_options"]["force_full_page_ocr"] is True and init["applied_options"]["ocr_langs"] == ["ru", "en"]
    for engine, expected in (("tesseract_cli", ["rus", "eng"]), ("rapidocr", ["iso:ru", "iso:en"])):
        r = rpc(cmd="init", options={**opts, "ocr_engine": engine})
        assert r["type"] == "initialized" and r["applied_options"]["ocr_langs"] == expected, r
    p.stdin.write('{"cmd":"shutdown"}\n')
    p.stdin.flush()
    p.wait(timeout=20)
