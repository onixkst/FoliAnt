"""tools/verify_env.py и tools/docling_probe.py — на заглушках (реальный Docling в облаке не нужен)."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import ROOT

sys.path.insert(0, str(ROOT / "tools"))


def write(p: Path, text: str):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


@pytest.fixture
def stub_docling(tmp_path):
    """Минимальное подобие дерева пакетов Docling: ровно то, что читает зонд."""
    s = tmp_path / "stub"
    for pkg in ("docling", "docling/datamodel", "docling_core", "docling_core/types", "docling_core/types/doc"):
        write(s / pkg / "__init__.py", "")
    write(s / "docling/document_converter.py", """
class DocumentConverter:
    def convert(self, source, headers=None, raises_on_error=True, max_num_pages=0, max_file_size=0,
                page_range=(1, 9), progress_callback=None): ...
""")
    write(s / "docling/datamodel/pipeline_options.py", """
from enum import Enum
class OcrMode(str, Enum):
    FULL_PAGE = "full_page"
class OcrOptions: model_fields = {}
class EasyOcrOptions(OcrOptions): model_fields = {"lang": 1, "mode": 1}
class TesseractOcrOptions(OcrOptions): model_fields = {"lang": 1, "force_full_page_ocr": 1}
class PdfPipelineOptions: model_fields = {"do_ocr": 1, "ocr_options": 1, "artifacts_path": 1}
""")
    write(s / "docling/datamodel/base_models.py", "from enum import Enum\nclass InputFormat(str, Enum):\n    PDF='pdf'\n    DOCX='docx'\n")
    write(s / "docling/datamodel/accelerator_options.py", "from enum import Enum\nclass AcceleratorDevice(str, Enum):\n    AUTO='auto'\n    CPU='cpu'\n    CUDA='cuda'\n")
    write(s / "docling_core/types/doc/document.py", """
class DoclingDocument:
    def export_to_markdown(self, from_element=0, page_no=None, page_break_placeholder=None): ...
""")
    return s


def probe(env_extra=None):
    env = {**os.environ, **(env_extra or {})}
    r = subprocess.run([sys.executable, str(ROOT / "tools" / "docling_probe.py")], capture_output=True, text=True,
                       encoding="utf-8", env=env, timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


def test_probe_without_docling_reports_cleanly(tmp_path):
    d = probe({"PYTHONPATH": str(tmp_path)})
    assert d["docling_importable"] is False and d["errors"] and d["python"]


def test_probe_introspects_stub(stub_docling):
    d = probe({"PYTHONPATH": str(stub_docling)})
    assert d["docling_importable"] and d["page_range"] is True
    assert d["page_no_export"] and d["page_break_placeholder"]
    assert d["ocr_classes"] == ["EasyOcrOptions", "TesseractOcrOptions"]
    assert d["ocr_mode"] and d["ocr_mode_values"] == ["full_page"]
    assert d["ocr_class_fields"]["EasyOcrOptions"] == {"lang": True, "mode": True, "force_full_page_ocr": False}
    assert d["ocr_class_fields"]["TesseractOcrOptions"]["force_full_page_ocr"] is True
    assert d["pipeline_fields"] == ["artifacts_path", "do_ocr", "ocr_options"]
    assert d["input_formats"] == ["pdf", "docx"] and d["accelerator_devices"] == ["auto", "cpu", "cuda"]


def test_probe_detects_missing_page_range(stub_docling):
    p = stub_docling / "docling/document_converter.py"
    p.write_text("class DocumentConverter:\n    def convert(self, source): ...\n", encoding="utf-8")
    assert probe({"PYTHONPATH": str(stub_docling)})["page_range"] is False


def test_verify_env_end_to_end(fake_ollama, stub_docling, tmp_path, monkeypatch, capsys):
    import verify_env
    verify_env.RESULTS.clear()
    monkeypatch.setenv("PYTHONPATH", str(stub_docling))
    out = tmp_path / "report"
    rc = verify_env.main(["--ollama-url", fake_ollama, "--docling-python", sys.executable, "--artifacts", str(tmp_path),
                          "--skip-server", "--out", str(out)])
    res = {r["code"]: r for r in verify_env.RESULTS}
    assert res["V01"]["status"] == "OK" and res["V03"]["status"] == "OK" and res["V09"]["status"] == "OK"
    assert res["V10"]["status"] == "OK"
    assert res["V20"]["status"] == "OK" and res["V22"]["status"] == "OK" and res["V24"]["status"] == "OK"
    assert res["V30"]["status"] == "OK" and res["V31"]["status"] == "OK" and res["V37"]["status"] == "OK"
    assert "V12" not in res                                    # --skip-server
    assert out.with_suffix(".txt").read_text(encoding="utf-8").count("[") >= 10
    assert json.loads(out.with_suffix(".json").read_text(encoding="utf-8"))["results"]
    assert rc == 0 or any(r["status"] == "FAIL" for r in verify_env.RESULTS)
    assert "Отчёт сохранён" in capsys.readouterr().out


def test_verify_env_dump_samples(fake_ollama, tmp_path):
    import verify_env
    verify_env.RESULTS.clear()
    d = tmp_path / "samples"
    verify_env.SAMPLES_DIR = d
    try:
        verify_env.check_ollama(fake_ollama)
    finally:
        verify_env.SAMPLES_DIR = None
    names = {p.name for p in d.iterdir()}
    assert {"ollama_version.json", "ollama_tags.json", "ollama_ps.json", "ollama_embed.json"} <= names
    assert any(n.startswith("ollama_show_qwen3_8b") for n in names)
    emb = json.loads((d / "ollama_embed.json").read_text(encoding="utf-8"))
    assert all(len(v) == 8 for v in emb["embeddings"])               # векторы обрезаны: образец компактный


def test_verify_env_docling_convert_with_fake_worker(tmp_path):
    import verify_env
    verify_env.RESULTS.clear()
    os.environ["FAKE_DOCLING_OPTS"] = json.dumps({"delay_per_page": 0})
    try:
        verify_env.check_docling_convert(sys.executable, None, worker=str(ROOT / "tools" / "fake_docling_worker.py"))
    finally:
        del os.environ["FAKE_DOCLING_OPTS"]
    res = {r["code"]: r for r in verify_env.RESULTS}
    assert res["V38"]["status"] == "OK" and res["V39"]["status"] == "OK", res
    assert "['2', '3']" in res["V38"]["detail"] and "['6']" in res["V38"]["detail"]


def test_verify_env_docling_convert_reports_wrong_numbering(tmp_path, monkeypatch):
    import verify_env
    verify_env.RESULTS.clear()
    monkeypatch.setenv("FAKE_DOCLING_OPTS", json.dumps({"delay_per_page": 0, "page_range": False}))     # воркер игнорирует диапазон
    verify_env.check_docling_convert(sys.executable, None, worker=str(ROOT / "tools" / "fake_docling_worker.py"))
    assert {r["code"]: r["status"] for r in verify_env.RESULTS}["V38"] == "FAIL"


def test_verify_env_reports_ollama_down_without_crashing(tmp_path):
    import verify_env
    verify_env.RESULTS.clear()
    verify_env.check_ollama("http://127.0.0.1:1")
    codes = {r["code"]: r["status"] for r in verify_env.RESULTS}
    assert codes["V20"] == "FAIL" and codes["V21"] == "SKIP"


def test_verify_env_scan_checks_on_fake_ollama(fake_ollama):
    """V40–V42: калибровка символ/токен, усечение (заглушка имитирует его флагом), think."""
    import verify_env
    from conftest import post_json
    verify_env.RESULTS.clear()
    verify_env.check_ollama_scan(fake_ollama, None)
    res = {r["code"]: r for r in verify_env.RESULTS}
    assert res["V40"]["status"] == "OK" and "симв./ток." in res["V40"]["detail"]
    assert res["V41"]["status"] == "WARN" and "не усекает" in res["V41"]["detail"]          # заглушка без усечения
    assert res["V42"]["status"] == "OK"
    post_json(f"{fake_ollama}/__control", {"truncate": True})
    verify_env.RESULTS.clear()
    verify_env.check_ollama_scan(fake_ollama, "qwen3:8b")
    assert {r["code"]: r["status"] for r in verify_env.RESULTS}["V41"] == "OK"


def test_verify_env_scan_checks_skip_when_ollama_is_down():
    import verify_env
    verify_env.RESULTS.clear()
    verify_env.check_ollama_scan("http://127.0.0.1:1", None)
    assert {r["code"]: r["status"] for r in verify_env.RESULTS} == {"V40": "SKIP", "V41": "SKIP", "V42": "SKIP"}


def test_verify_env_embedding_quality_check(fake_ollama):
    import verify_env
    verify_env.RESULTS.clear()
    verify_env.check_embedding_quality(fake_ollama)
    r = {x["code"]: x for x in verify_env.RESULTS}["V43"]
    assert r["status"] == "OK" and "размерность" in r["detail"]
    verify_env.RESULTS.clear()
    verify_env.check_embedding_quality("http://127.0.0.1:1")
    assert {x["code"]: x["status"] for x in verify_env.RESULTS}["V43"] == "WARN"
