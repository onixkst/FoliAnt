"""M2: имена файлов, отчёт качества, настройки, поиск интерпретатора, список файлов, привязка исходников, правила."""
from __future__ import annotations

import os
import shutil
import time
from pathlib import Path

import pytest

from app.core.db import Database
from app.docling import docs, interpreter, naming, options, quality, rules, scan
from conftest import DATA


# ------------------------------------- имена файлов -----------------------------------------
def test_naming_matches_convert_folder_script_for_windows_paths():
    """`D:\\docs\\a\\b.pdf` → `a__b` (как `__`.join(rel.parts) в convert_folder.py), кириллица и пробелы сохраняются."""
    assert naming.output_stem(r"D:\docs\a\b.pdf", r"D:\docs") == "a__b"
    assert naming.output_stem(r"D:\Документы\Раздел 1\Файл (1).PDF", r"D:\Документы") == "Раздел 1__Файл (1)"
    assert naming.output_stem(r"D:\docs\one.pdf", r"D:\docs") == "one"
    assert naming.output_stem("/home/u/docs/sub/x.pdf", "/home/u/docs") == "sub__x"


def test_naming_single_file_uses_stem_only_and_foreign_root_falls_back():
    assert naming.output_stem(r"D:\x\y\z.pdf", None) == "z"
    assert naming.output_stem(r"D:\x\y\z.pdf", r"E:\other") == "z"               # файл вне корня


def test_naming_templates():
    f = lambda t: naming.output_stem(r"D:\docs\a\b.pdf", r"D:\docs", t)   # noqa: E731
    assert f("{stem}") == "b" and f("{parent}_{stem}") == "a_b" and f("{root}__{path}") == "docs__a__b" and f("{path}-{ext}") == "a__b-pdf"
    assert naming.validate_template("{path}") is None and naming.validate_template("") == "empty"
    assert naming.validate_template("{bogus}") == "unknown_field" and naming.validate_template("{path") == "syntax"


def test_naming_sanitizes_and_limits_length():
    assert naming.sanitize('a<b>c:d"e|f?g*') == "a_b_c_d_e_f_g_"
    assert naming.sanitize("CON") == "CON_" and naming.sanitize("  ..  ") == "_"
    long = naming.output_stem("/r/" + "/".join(["очень_длинное_имя_папки"] * 12) + "/f.pdf", "/r")
    assert len(long) <= naming.MAX_NAME and "~" in long
    assert naming.output_stem("/r/" + "/".join(["очень_длинное_имя_папки"] * 12) + "/f.pdf", "/r") == long      # детерминированно


def test_naming_collisions_get_extension():
    m = naming.unique_names([("/r/a.pdf", "a"), ("/r/a.docx", "a"), ("/r/b.pdf", "b")])
    assert m == {"/r/a.pdf": "a.pdf", "/r/a.docx": "a.docx", "/r/b.pdf": "b"}


# ----------------------------------- отчёт качества --------------------------------------------
def test_quality_flags_empty_near_empty_and_below_median():
    chars = {1: 1500, 2: 1400, 3: 0, 4: 12, 5: 150, 6: 1600, 7: 1450, 8: 1500}
    r = quality.analyze(chars)
    flags = {p["page"]: p["flags"] for p in r["pages"]}
    assert flags[3] == ["empty"] and flags[4] == ["near_empty"] and flags[5] == ["below_median"]     # 150 < 20 % медианы (1450)
    assert flags[1] == [] and r["suspicious"] == [3, 4, 5] and r["empty"] == [3]
    assert r["median_chars"] == 1450 and r["level"] == "red"       # подозрительны 3 из 8 страниц (> 30 %)


def test_quality_thresholds_are_configurable():
    chars = {1: 100, 2: 100, 3: 40}
    assert quality.analyze(chars, min_chars=30)["suspicious"] == []
    assert quality.analyze(chars, min_chars=50)["suspicious"] == [3]
    assert quality.analyze({1: 1000, 2: 400}, median_ratio=0.2)["suspicious"] == []
    assert quality.analyze({1: 1000, 2: 1000, 3: 400}, median_ratio=0.5)["suspicious"] == [3]


def test_quality_garbage_and_levels():
    assert quality.garbage_ratio("abc \ufffd\ufffd\x01") == pytest.approx(3 / 7) and quality.garbage_ratio("") == 0.0
    r = quality.analyze({i: 1000 for i in range(1, 6)}, {1: 0.05})
    assert r["pages"][0]["flags"] == ["garbage"] and r["level"] == "yellow" and r["garbage_ratio"] == pytest.approx(0.01)
    assert quality.analyze({1: 1000, 2: 1000, 3: 1000})["level"] == "green"
    assert quality.analyze({1: 0, 2: 0, 3: 1000})["level"] == "red"                      # больше трети страниц подозрительны
    assert quality.analyze({})["level"] == "red"


def test_quality_page_marked_ok_is_not_suspicious():
    r = quality.analyze({1: 1000, 2: 0, 3: 1000}, ok_pages={2})
    assert r["suspicious"] == [] and r["level"] == "green" and next(p for p in r["pages"] if p["page"] == 2)["ok"]


def test_markdown_split_replace_and_group():
    md = (DATA / "md" / "ru_manual.md").read_text(encoding="utf-8")
    pages = quality.split_markdown_pages(md)
    assert sorted(pages) == [1, 2, 3, 4, 5, 6] and "REG_0x1F" in pages[2]
    new = quality.replace_page_sections(md, {2: "ЗАМЕНЁННЫЙ ТЕКСТ", 9: "новая страница"})
    p2 = quality.split_markdown_pages(new)
    assert p2[2] == "ЗАМЕНЁННЫЙ ТЕКСТ" and p2[9] == "новая страница" and p2[3] == pages[3] and new.startswith("# ru_manual")
    assert list(p2) == sorted(p2)                                                       # порядок страниц сохраняется
    gone = quality.replace_page_sections(md, {3: ""})
    assert 3 not in quality.split_markdown_pages(gone)                                  # пустая страница — без маркера
    assert quality.group_consecutive([12, 3, 4, 5, 9, 11]) == [(3, 5), (9, 9), (11, 12)]
    assert quality.group_consecutive([]) == []


def test_analyze_markdown_of_script_made_file_with_missing_page():
    q = quality.analyze_markdown((DATA / "md" / "sub__mixed.md").read_text(encoding="utf-8"))
    assert q["total_pages"] == 2 and q["level"] in ("green", "yellow")


# -------------------------------------- настройки конвертации ----------------------------------------
def test_option_defaults_match_convert_folder_script():
    d = options.DEFAULTS
    assert d["do_ocr"] is True and d["ocr_engine"] == "easyocr" and d["ocr_langs"] == ["ru", "en"] and d["force_full_page_ocr"] is False
    assert d["skip_existing"] is True and d["name_template"] == "{path}" and d["portion_pages"] == 10 and d["output_formats"] == ["md"]
    assert d["do_formulas"] is d["do_code"] is d["do_picture_description"] is False and d["unload_ollama"] is True


@pytest.mark.parametrize("key,value,code", [
    ("ocr_engine", "magic", "bad_option"), ("device", "tpu", "bad_option"), ("images_scale", 9, "out_of_range"),
    ("num_threads", 0, "out_of_range"), ("do_ocr", "yes", "bad_type"), ("portion_pages", 2.5, "bad_type"),
    ("output_formats", ["pdf"], "bad_option"), ("ocr_langs", [], "required"), ("name_template", "{zzz}", "template_unknown_field"),
    ("document_timeout", 5, "out_of_range"),
])
def test_option_validation(key, value, code):
    with pytest.raises(options.OptionError) as e:
        options.validate_options({key: value})
    assert e.value.code == code


def test_options_normalization():
    v = options.validate_options({"output_formats": ["json", "html", "json"], "ocr_langs": "ru, en ,de", "num_threads": None})
    assert v["output_formats"] == ["md", "json", "html"] and v["ocr_langs"] == ["ru", "en", "de"] and v["num_threads"] is None
    assert options.validate_options({"output_formats": []})["output_formats"] == ["md"]        # Markdown обязателен
    assert "name_template" not in options.pipeline_options({}) and "do_ocr" in options.pipeline_options({})
    assert options.options_hash({"do_ocr": True}) != options.options_hash({"do_ocr": False})
    assert options.options_hash({"portion_pages": 5}) == options.options_hash({"portion_pages": 50})      # настройки задачи на хеш не влияют


def test_availability_from_capabilities():
    assert all(v["available"] for k, v in options.availability(None).items() if not k.startswith("_"))   # запасной список: всё доступно
    caps = {"pipeline_fields": ["do_ocr", "ocr_options", "do_table_structure"], "ocr_engines": ["easyocr"]}
    a = options.availability(caps)
    assert a["do_ocr"]["available"] and not a["do_formulas"]["available"] and a["do_formulas"]["reason"] == "field_missing"
    assert not a["images_scale"]["available"] and a["_ocr_engines"]["engines"] == ["easyocr"]


# -------------------------------------- интерпретатор ----------------------------------------
def test_find_python_configured_wins_and_is_not_guessed(tmp_path):
    py = tmp_path / "python.exe"
    py.write_text("x")
    assert interpreter.find_python(str(py), probe=lambda p: False) == (str(py), "setting")
    assert interpreter.find_python(str(tmp_path / "nope.exe")) == (None, "configured_missing")


def test_find_python_autodetect_order(tmp_path):
    good = tmp_path / "docling-env" / "bin" / "python"
    good.parent.mkdir(parents=True)
    good.write_text("x")
    found, src = interpreter.find_python("", exists=os.path.exists, probe=lambda p: p == str(good), env={}, home=tmp_path)
    assert (found, src) == (str(good), "auto")
    assert interpreter.find_python("", probe=lambda p: False, env={}, home=tmp_path) == (None, "missing")
    c = interpreter.candidates({"DOCLING_PYTHON": "/x/py"}, tmp_path)
    assert c[0] == "/x/py" and len(set(c)) == len(c)


def test_has_docling_probe_runs_target_interpreter():
    import sys
    assert interpreter.has_docling(sys.executable) is False                          # в окружении тестов Docling нет
    assert interpreter.has_docling("/definitely/missing/python") is False


# ---------------------------------------- список файлов -----------------------------------------
@pytest.fixture
def tree(tmp_path):
    root = tmp_path / "Исходные документы"
    (root / "sub").mkdir(parents=True)
    shutil.copy(DATA / "pdf" / "ru_manual.pdf", root / "ru_manual.pdf")
    shutil.copy(DATA / "pdf" / "en_guide.pdf", root / "en_guide.pdf")
    shutil.copy(DATA / "pdf" / "sub" / "mixed.pdf", root / "sub" / "mixed.pdf")
    (root / "notes.docx").write_bytes(b"PK")
    (root / "readme.txt").write_text("x")
    return root


@pytest.fixture
def store(tmp_path):
    return docs.DocStore(Database(tmp_path / "d.db"))


def test_scan_folder_lists_supported_formats_with_pages_and_states(tree, tmp_path, store):
    out = tmp_path / "md"
    res = scan.scan(str(tree), recursive=True, extensions=scan.extension_map(None), output_dir=out, template="{path}", store=store)
    names = [f["rel"] for f in res["files"]]
    assert names == sorted(names) and "readme.txt" not in names and len(names) == 4
    by = {f["rel"]: f for f in res["files"]}
    assert by["ru_manual.pdf"]["pages"] == 6 and by[os.path.join("sub", "mixed.pdf")]["pages"] == 3 and by["notes.docx"]["pages"] is None
    assert by[os.path.join("sub", "mixed.pdf")]["md"].endswith("sub__mixed.md") and all(f["state"] == "new" for f in res["files"])
    s = scan.summarize(res["files"], skip_existing=True, pages_per_min=None)
    assert s["to_process"] == 4 and s["pages"] == 6 + 4 + 3 + 1 and s["eta_seconds"] is None
    assert scan.summarize(res["files"], skip_existing=True, pages_per_min=60)["eta_seconds"] == pytest.approx(14 / 60 * 60)


def test_scan_non_recursive_and_single_file_and_missing(tree, tmp_path, store):
    kw = dict(extensions=scan.extension_map(None), output_dir=tmp_path / "md", template="{path}", store=store)
    assert [f["rel"] for f in scan.scan(str(tree), recursive=False, **kw)["files"]] == ["en_guide.pdf", "notes.docx", "ru_manual.pdf"]
    one = scan.scan(str(tree / "ru_manual.pdf"), recursive=True, **kw)
    assert len(one["files"]) == 1 and one["files"][0]["md"].endswith("ru_manual.md")
    assert scan.scan(str(tree / "nope"), recursive=True, **kw)["error"] == "not_found"
    assert scan.scan(str(tree / "readme.txt"), recursive=True, **kw)["error"] == "unsupported_format"
    only_pdf = scan.extension_map(["pdf"])
    assert {f["ext"] for f in scan.scan(str(tree), recursive=True, **{**kw, "extensions": only_pdf})["files"]} == {"pdf"}


def test_scan_states_new_done_changed_md_newer(tree, tmp_path, store):
    out = tmp_path / "md"
    out.mkdir()
    kw = dict(extensions=scan.extension_map(None), output_dir=out, template="{path}", store=store)
    src = tree / "ru_manual.pdf"
    md = out / "ru_manual.md"
    md.write_text("# x\n", encoding="utf-8")
    st = os.stat(src)
    state = lambda: {f["rel"]: f["state"] for f in scan.scan(str(tree), recursive=True, **kw)["files"]}["ru_manual.pdf"]   # noqa: E731
    assert state() == "done"                                                    # .md без записи (сделан скриптом) — пропустить
    os.utime(md, (st.st_mtime - 100, st.st_mtime - 100))
    assert state() == "changed"                                                 # исходник новее .md
    os.utime(md, None)
    store.upsert(str(md), src_path=str(src), sha256=docs.sha256_file(src), src_size=st.st_size, src_mtime=st.st_mtime,
                 pages=6, paginated=True, settings={}, quality={})
    assert state() == "done"
    os.utime(src, (st.st_mtime + 500, st.st_mtime + 500))                       # просто «обновилась дата» — содержимое то же
    assert state() == "done"
    with open(src, "ab") as fh:
        fh.write(b"\n%changed")
    assert state() == "changed"
    shutil.copy(DATA / "pdf" / "ru_manual.pdf", src)
    os.utime(src, (st.st_mtime, st.st_mtime))
    time.sleep(0.01)
    db = store.db
    db.execute("UPDATE docs SET converted_at=? WHERE md_path=?", (time.time() - 3600, str(md)))
    os.utime(md, None)
    assert state() == "md_newer"                                                # .md правили вручную после конвертации


# ------------------------------------ привязка старых .md ---------------------------------------
def test_bind_legacy_md_to_sources_by_reverse_naming(tree, tmp_path, store):
    md_dir = tmp_path / "md"
    shutil.copytree(DATA / "md", md_dir)                                        # ru_manual, en_guide, sub__mixed, no_markers
    res = docs.bind_legacy(store, md_dir, tree)
    assert sorted(b["md"] for b in res["bound"]) == ["en_guide.md", "ru_manual.md", "sub__mixed.md"]
    assert res["missing"] == ["no_markers.md"] and res["ambiguous"] == []
    d = store.by_md(str(md_dir / "sub__mixed.md"))
    assert d["src_path"] == str(tree / "sub" / "mixed.pdf") and d["settings"] == {"legacy": True}
    assert d["quality"]["total_pages"] == 2 and d["sha256"] == docs.sha256_file(tree / "sub" / "mixed.pdf")
    again = docs.bind_legacy(store, md_dir, tree)
    assert again["bound"] == [] and again["already_known"] == 3                 # повторная привязка ничего не дублирует


def test_bind_legacy_detects_ambiguity_and_underscores_in_names(tmp_path, store):
    root = tmp_path / "src"
    (root / "a").mkdir(parents=True)
    (root / "a__b").mkdir()
    (root / "a" / "b__c.pdf").write_bytes(b"%PDF")                 # a/b__c  и  a__b/c  дают одно имя a__b__c
    (root / "a__b" / "c.pdf").write_bytes(b"%PDF")
    (root / "a" / "solo.pdf").write_bytes(b"%PDF")
    md = tmp_path / "md"
    md.mkdir()
    for n in ("a__b__c.md", "a__solo.md"):
        (md / n).write_text("# x\n[Стр. 1]\n\ntext text text\n", encoding="utf-8")
    res = docs.bind_legacy(store, md, root)
    assert [b["md"] for b in res["bound"]] == ["a__solo.md"] and res["ambiguous"][0]["md"] == "a__b__c.md" and len(res["ambiguous"][0]["candidates"]) == 2


# -------------------------------------------- правила ------------------------------------------------
def ctx(**kw):
    caps = {"page_range": True, "ocr_engines": ["easyocr", "tesseract_cli"], "ocr_langs": {"easyocr": ["en", "ru"]},
            "torch": {"cuda": True}}
    base = dict(python="/py", python_source="setting", capabilities=caps, options=dict(options.DEFAULTS), artifacts_path="/models",
                offline=True, artifacts={"path": "/models", "exists": True, "missing": []}, free_bytes=50 * 1024 ** 3)
    base.update(kw)
    return rules.ConvertContext(**base)


def codes(ws):
    return [w["code"] for w in ws]


def test_rules_healthy_has_no_warnings():
    assert rules.check_convert(ctx()) == []


def test_rules_docling_and_models_missing():
    assert codes(rules.check_convert(ctx(python=None, python_source="missing"))) == ["DOCLING_MISSING"]
    assert codes(rules.check_convert(ctx(artifacts_path=None, artifacts=None))) == ["DOCLING_MODELS_MISSING"]
    ws = rules.check_convert(ctx(artifacts={"path": "/models", "exists": True, "missing": ["layout"]}))
    assert codes(ws) == ["DOCLING_MODELS_MISSING"] and ws[0]["params"]["missing"] == "layout" and ws[0]["level"] == "error"
    assert rules.check_convert(ctx(artifacts_path=None, artifacts=None, offline=False)) == []      # онлайн-режим: модели скачаются


def test_rules_ocr_language_and_engine():
    o = dict(options.DEFAULTS, ocr_langs=["ru", "en", "de"])
    w = rules.check_convert(ctx(options=o))
    assert codes(w) == ["OCR_LANG_MISSING"] and w[0]["params"] == {"engine": "easyocr", "lang": "de"}
    assert codes(rules.check_convert(ctx(options=dict(options.DEFAULTS, ocr_engine="rapidocr")))) == ["OCR_LANG_MISSING"]
    assert rules.check_convert(ctx(options=dict(options.DEFAULTS, do_ocr=False, ocr_langs=["xx"]))) == []


def test_rules_gpu_vram_and_page_range():
    nogpu = {"page_range": False, "torch": {"cuda": False}, "ocr_engines": ["easyocr"]}
    ws = rules.check_convert(ctx(capabilities=nogpu))
    assert set(codes(ws)) == {"DOCLING_NO_GPU", "DOCLING_NO_PAGE_RANGE"} and all(w["level"] == "info" for w in ws)
    shared = rules.check_convert(ctx(ollama_loaded=["qwen3:8b"], options=dict(options.DEFAULTS, unload_ollama=False)))
    assert codes(shared) == ["VRAM_SHARED"] and shared[0]["fix"] == {"kind": "unload_models"}
    assert rules.check_convert(ctx(ollama_loaded=["qwen3:8b"])) == []                    # unload_ollama включён — предупреждать нечего
    assert rules.check_convert(ctx(ollama_loaded=["m"], options=dict(options.DEFAULTS, unload_ollama=False, device="cpu"))) == []


def test_rules_files_and_disk():
    files = [{"name": "a.pdf", "state": "changed", "size": 10, "selected": True}, {"name": "b.pdf", "state": "md_newer", "size": 10, "selected": True},
             {"name": "c.pdf", "state": "changed", "size": 10, "selected": False}]
    assert codes(rules.check_convert(ctx(files=files))) == ["SRC_CHANGED", "MD_NEWER_THAN_SRC"] or set(codes(rules.check_convert(ctx(files=files)))) == {"SRC_CHANGED", "MD_NEWER_THAN_SRC"}
    low = rules.check_convert(ctx(free_bytes=500 * 1024 ** 2))
    assert codes(low) == ["DISK_LOW"] and low[0]["level"] == "warn"
    big = [{"name": "x", "state": "new", "size": 100 * 1024 ** 3, "selected": True}]
    assert codes(rules.check_convert(ctx(files=big, free_bytes=10 * 1024 ** 3))) == ["DISK_LOW"]       # диска не хватит на результат
    assert rules.free_disk(str(Path("/definitely/not/there/x"))) is not None                          # поднимается до существующей папки


def test_python_autodetect_is_cached_and_not_found_is_not(tmp_path, monkeypatch):
    from app.core.db import Database
    from app.core.settings import SettingsStore
    from app.docling import service as svc_mod
    calls = []

    def fake_find(configured=""):
        calls.append(configured)
        return ("/py", "auto") if len(calls) > 1 else (None, "missing")

    monkeypatch.setattr(svc_mod.interpreter, "find_python", fake_find)
    db = Database(tmp_path / "x.db")
    s = svc_mod.DoclingService(SettingsStore(db), db, tmp_path)
    assert s.python() == (None, "missing") and s.python() == ("/py", "auto")     # «не найден» не кэшируется (мог быть только что установлен)
    assert s.python() == ("/py", "auto") and len(calls) == 2                      # а найденный — кэшируется
    s.settings.set_many({"docling.python": "/other"})
    s.python()
    assert len(calls) == 3                                                         # смена настройки сбрасывает кэш
