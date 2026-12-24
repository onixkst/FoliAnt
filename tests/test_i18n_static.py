"""i18n: паритет ключей RU/EN, отсутствие захардкоженных строк и внешних ресурсов во фронтенде."""
from __future__ import annotations

import json
import re

from app.core import i18n
from conftest import ROOT

STATIC = ROOT / "static"
OWN_FILES = [p for p in STATIC.rglob("*") if p.is_file() and p.suffix in {".js", ".html", ".css"} and "vendor" not in p.parts]
CYRILLIC = re.compile("[А-Яа-яЁё]")


def load(name):
    return json.loads((ROOT / "i18n" / name).read_text(encoding="utf-8"))


def test_ui_keys_match_between_languages():
    ru, en = set(load("ru.json")), set(load("en.json"))
    assert i18n.normalize_keys(ru) == i18n.normalize_keys(en), (
        sorted(i18n.normalize_keys(ru) ^ i18n.normalize_keys(en)))


def test_help_keys_and_sections_match():
    ru, en = load("help.ru.json"), load("help.en.json")
    assert set(ru) == set(en)
    required = {"title", "what", "more", "less", "recommend", "when"}
    optional = {"recommend_8gb", "recommend_12gb", "todo_verify"}
    for k in ru:
        assert set(ru[k]) == set(en[k]), k                         # одинаковый набор полей в обоих языках
        assert required <= set(ru[k]) <= required | optional, k
        assert all(isinstance(v, str) and v.strip() for v in (*ru[k].values(), *en[k].values())), k


def test_no_empty_translations():
    for name in ("ru.json", "en.json"):
        for k, v in load(name).items():
            assert isinstance(v, str) and v.strip(), (name, k)


def test_plural_forms_complete():
    ru, en = load("ru.json"), load("en.json")
    for base in {i18n.plural_base(k) for k in ru if i18n.plural_base(k) != k}:
        assert {f"{base}.{c}" for c in ("one", "few", "many", "other")} <= set(ru), base
        assert {f"{base}.{c}" for c in ("one", "other")} <= set(en), base


def test_placeholders_match_between_languages():
    ru, en = load("ru.json"), load("en.json")
    for k in set(ru) & set(en):
        assert set(re.findall(r"\{(\w+)\}", ru[k])) == set(re.findall(r"\{(\w+)\}", en[k])), k


def _strip_comments(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)            # /* … */ (js, css)
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)             # <!-- … -->
    return re.sub(r"(?<![:\"'])//[^\n]*", "", text)               # // … (но не http://)


def test_cyrillic_only_in_dictionaries_and_comments():
    """Тексты интерфейса — только в i18n/*.json. Комментарии в коде на русском допустимы."""
    offenders = []
    for p in OWN_FILES:
        for n, line in enumerate(_strip_comments(p.read_text(encoding="utf-8")).splitlines(), 1):
            if CYRILLIC.search(line):
                offenders.append(f"{p.relative_to(ROOT)}:{n}: {line.strip()[:80]}")
    assert not offenders, "захардкоженные строки интерфейса:\n" + "\n".join(offenders)


def _used_static_keys():
    keys = set()
    for p in STATIC.rglob("*.js"):
        if "vendor" in p.parts:
            continue
        src = p.read_text(encoding="utf-8")
        for m in re.finditer(r"""\bt(?:n)?\(\s*(['"`])([A-Za-z0-9_.\-]+)\1""", src):
            keys.add((m.group(2), "n" if re.match(r"\btn\(", src[m.start():m.start() + 3]) else "t"))
    return keys


def test_all_literal_keys_used_in_js_exist():
    ru, en = load("ru.json"), load("en.json")
    missing = []
    for key, kind in _used_static_keys():
        for name, d in (("ru", ru), ("en", en)):
            ok = (f"{key}.other" in d) if kind == "n" else (key in d)
            if not ok:
                missing.append(f"{name}:{key}")
    assert not missing, sorted(missing)


def test_dynamic_key_families_exist():
    """Ключи, собираемые в коде по шаблону (`state.${x}` и т. п.), перечислены здесь явно."""
    ru, en = load("ru.json"), load("en.json")
    from app.core.settings import DEFINITIONS
    from app.core.tasks import FINAL_STATES, ACTIVE_STATES
    from app.core.warnings import CATALOG
    from app.docling.options import OPTION_DEFS
    from app.ollama.params import PARAM_DEFS
    from app.ollama import params as P
    from app.scan import options as SO, prompts as PR
    from app.rag import options as RO
    from app.scan import compare_options as CMPO
    families = {
        "state.{}": sorted(FINAL_STATES | ACTIVE_STATES) + ["pausing"],
        "toast.task.{}": sorted(FINAL_STATES),
        "nav.{}": ["docling", "search", "history", "memory", "models", "settings", "lab"],
        "metric.{}": ["tokens_per_s", "prompt_tokens", "vram_gb", "gpu_util"],
        "log.level.{}": ["info", "warn", "error"],
        "help.section.{}": ["what", "more", "less", "recommend", "when"],
        "task.mode.{}": ["minimal", "animated", "detailed"],
        "picker.title.{}": ["file", "files", "folder"],
        "picker.place.{}": ["home", "desktop", "documents", "downloads"],
        "settings.group.{}": ["ui", "window", "tasks", "notify", "files", "paths", "about"],
        "unitname.{}": ["windows", "pages", "files", "chunks"],
        "stage.demo.{}": ["read", "window", "model", "found"],
        "error.{}": ["app_closed", "cancelled_externally", "fs_not_found", "fs_not_dir", "fs_denied", "fs_empty_path",
                     "fs_error", "error", "ollama_down"],
        "size.{}": ["b", "kb", "mb", "gb", "tb"],
        "counter.{}": ["found", "truncated", "quotes_ok", "quotes_near", "quotes_bad", "chunks", "docs"],
        "models.state.{}": ["connected", "down", "not_found", "unknown"],
        "models.env.source.{}": ["process", "user", "machine"],
        "models.gpu.state.{}": ["ok", "not_found", "failed"],
        "models.group.{}": ["llm", "embedding"],
        "models.kind.mark_{}": ["llm", "embedding"],
        "preset.{}": ["fast", "balanced", "accurate", "custom"],
        "preset.{}.desc": ["fast", "balanced", "accurate"],
        "vram.level.{}": ["green", "yellow", "red", "unknown"],
        "fix.{}": ["set_param", "start_ollama", "unload_models", "open_page.models"],
        "param.{}": [d.key for d in PARAM_DEFS],
        "docling.check.{}": ["python", "docling", "torch", "cuda", "artifacts", "ocr", "formats", "page_range", "page_no", "offline"],
        "docling.hint.{}": ["docling", "torch", "cuda", "artifacts", "ocr", "page_range", "page_no", "offline"],
        "docling.python_{}": ["setting", "auto", "missing", "configured_missing"],
        "docling.state.{}": ["new", "done", "changed", "md_newer"],
        "docling.quality.{}": ["green", "yellow", "red", "n_a"],
        "docling.flag.{}": ["empty", "near_empty", "below_median", "garbage", "ok"],
        "docopt.group.{}": ["ocr", "accel", "tables", "enrich", "images", "output", "job"],
        "docopt.engine.{}": ["auto", "easyocr", "rapidocr", "tesseract", "tesseract_cli", "ocrmac"],
        "docopt.{}": [d.key for d in OPTION_DEFS],
        "stage.docling.{}": ["prepare", "convert", "save"],
        "fix.open_page.{}": ["models", "settings", "memory"],
        "scan.opt.{}": list(SO.SPEC),
        "scan.final_mode.{}": list(SO.FINAL_MODES),
        "scan.lang.{}": list(SO.LANGS),
        "scan.prompt.{}": list(PR.PROMPT_KEYS),
        "scan.unit.{}": list(SO.UNITS),
        "search.mode.{}": ["scan", "rag", "hybrid"],
        "search.blocked.{}": ["no_files", "no_question", "warnings", "compare_mode", "no_model_b", "same_model"],
        "res.cite.{}": ["ok", "near", "bad"],
        "res.col.{}": ["doc", "pages", "finding", "cites", "model"],
        "res.view.{}": list(SO.VIEWS),
        "stage.scan.{}": ["prepare", "scan", "final"],
        "viewer.fb_{}": ["missing", "notpdf", "failed", "nosource"],
        "task.{}": ["search_scan", "index_build", "search_rag", "search_words", "search_compare"],
        "rag.opt.{}": list(RO.SPEC),
        "rag.opts.{}": ["rag", "hybrid", "words"],
        "rag.words_match.{}": list(RO.WORDS_MATCH),
        "search.mode.{}.desc": ["scan", "rag", "hybrid", "words"],
        "res.src.{}": ["emb", "fts", "both", "neighbor"],
        "res.src.{}.desc": ["emb", "fts", "both", "neighbor"],
        "stage.index.{}": ["prepare", "chunk", "embed"],
        "stage.search.{}": ["retrieve", "answer"],
        "index.chunks.{}": ["other"],
        "stage.compare.{}": ["prepare", "model_a", "model_b"],
        "counter.{}_A": ["found", "truncated", "quotes_ok", "quotes_near", "quotes_bad"],
        "counter.{}_B": ["found", "truncated", "quotes_ok", "quotes_near", "quotes_bad"],
        "cmp.sample.{}": list(CMPO.SAMPLE_MODES),
        "cmp.m.{}": ["windows", "found", "seconds", "sec_per_window", "tokens_per_s", "final_seconds", "verified_pct", "quotes", "truncated", "errors"],
        "cmp.cls.{}": ["both", "only_a", "only_b", "none", "error", "pending"],
        "cmp.status.{}": ["ok", "none", "empty", "error", "pending", "skipped"],
        "history.kind.{}": ["search", "docling", "index.build"],
        "tpl.{}.name": ["params", "limits", "specs", "errors", "steps", "exact"],
        "tpl.{}.question": ["params", "limits", "specs", "errors", "steps", "exact"],
        "history.confirm_{}": ["selected", "older", "failed", "all"],
        "memory.label.{}": ["app", "docling", "ollama", "ollama_external", "webview", "child"],
        "memory.worker.{}": ["stopped", "warm", "busy"],
    }
    missing = [pattern.format(v) for pattern, values in families.items() for v in values
               if pattern.format(v) not in ru or pattern.format(v) not in en]
    for d in (x for x in DEFINITIONS if not x.hidden):
        for dct in (ru, en):
            if f"setting.{d.key}" not in dct:
                missing.append(f"setting.{d.key}")
        for opt in d.options or ():
            if f"setting.{d.key}.opt.{opt}" not in ru or f"setting.{d.key}.opt.{opt}" not in en:
                missing.append(f"setting.{d.key}.opt.{opt}")
        if d.help:
            assert d.help in load("help.ru.json"), d.help
    for code in CATALOG:
        for part in ("title", "body", "action"):
            for dct in (ru, en):
                if f"warn.{code}.{part}" not in dct:
                    missing.append(f"warn.{code}.{part}")
    helps = load("help.ru.json")
    for d in PARAM_DEFS:                                              # у каждого параметра есть справка («?»)
        if d.key not in helps:
            missing.append(f"help:{d.key}")
    for var, hk in (("OLLAMA_FLASH_ATTENTION", "flash_attention"), ("OLLAMA_KV_CACHE_TYPE", "kv_cache_type"),
                    ("OLLAMA_NUM_PARALLEL", "num_parallel"), ("OLLAMA_MAX_LOADED_MODELS", "max_loaded_models"),
                    ("OLLAMA_MODELS", "models_dir")):
        assert var in P.SERVER_ENV and hk in helps, var
    for hk in ("preset", "advanced", "vram_estimate", "manual_vram", "kind", "docling_check", "docling_models", "docling_offline",
               "quality_report", "bind_sources", "do_ocr", "ocr_engine", "ocr_langs", "force_full_page_ocr", "accelerator", "tables",
               "formulas_code", "pictures", "images_scale", "output_formats", "doc_timeout", "name_template", "portion_pages",
               "skip_existing", "on_error", "unload_ollama", "recursive", "search_mode", "search_scope", "results_view",
               *(f"scan_{k}" for k in SO.SPEC if k != "answer_lang_custom"), "scan_prompts", "memory_use", "history", "templates", "profiles", "profile_paths", "diagnostics", "compare_models", "compare_sample", "compare_unload", "index_build", "hybrid_risk", "rag_prefixes",
               *(f"rag_{k}" for k in RO.SPEC if k not in ("query_prefix", "doc_prefix", "chunk_unit"))):
        assert hk in helps, hk
    for unit in ("windows", "pages", "files", "chunks", "items"):
        assert f"unit.{unit}.other" in ru and f"unit.{unit}.other" in en
    assert not missing, missing


def test_demo_warning_texts_exist():
    ru = load("ru.json")
    assert all(f"warn.DEMO_NOTICE.{p}" in ru for p in ("title", "body", "action"))


# --------------------------- офлайн: нет внешних ресурсов ---------------------
URL_RE = re.compile(r"""(?:https?:)?//[A-Za-z0-9.\-]+\.[A-Za-z]{2,}[^\s"'`)<>]*""")
NAMESPACE_OK = ("http://www.w3.org/",)


def test_no_external_urls_in_static():
    """Ни CDN, ни внешних шрифтов; URI пространств имён SVG (`http://www.w3.org/…`) — не запросы."""
    bad = []
    for p in STATIC.rglob("*"):
        if not p.is_file() or p.suffix not in {".js", ".html", ".css", ".mjs", ".svg", ".json"}:
            continue
        if "licenses" in p.parts or p.relative_to(STATIC).parts[:2] == ("vendor", "pdfjs"):
            continue            # pdf.js: в коде есть адреса пространств имён XML и текст лицензии; запросов наружу CSP не допускает
        text = p.read_text(encoding="utf-8", errors="replace")
        for m in re.finditer(r"https?://[^\s\"'`)<>]+", text):
            url = m.group(0)
            if not url.startswith(NAMESPACE_OK):
                bad.append(f"{p.relative_to(ROOT)}: {url}")
        for m in re.finditer(r"""(?:src|href)\s*=\s*["']//""", text):
            bad.append(f"{p.relative_to(ROOT)}: протокол-относительная ссылка")
    assert not bad, bad


def test_html_has_no_inline_script_or_style():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    assert not re.search(r"<script(?![^>]*\bsrc=)[^>]*>", html)         # только внешние скрипты
    assert " style=" not in html and "<style" not in html and " onclick=" not in html


def test_vendor_licenses_present():
    names = {p.name for p in (STATIC / "vendor" / "licenses").iterdir()}
    assert {"htm.LICENSE", "preact.LICENSE"} <= names


def test_js_has_no_eval_or_inline_handlers():
    for p in STATIC.rglob("*.js"):
        if "vendor" in p.parts:
            continue
        src = p.read_text(encoding="utf-8")
        assert not re.search(r"\beval\(|new Function\(|innerHTML\s*=", src), p.name


def test_toast_keys_used_in_js_exist():
    """Ключи, переданные в toast('вид', 'ключ', …), тоже должны быть в обоих словарях (прямым вызовом t(...) они не видны)."""
    ru, en = load("ru.json"), load("en.json")
    missing = []
    for p in STATIC.rglob("*.js"):
        if "vendor" in p.parts:
            continue
        for m in re.finditer(r"""\btoast\(\s*'(?:success|error|warn|info)'\s*,\s*'([A-Za-z0-9_.\-]+)'""", p.read_text(encoding="utf-8")):
            for name, d in (("ru", ru), ("en", en)):
                if m.group(1) not in d:
                    missing.append(f"{name}:{m.group(1)}")
    assert not missing, sorted(set(missing))


def test_builtin_template_texts_match_the_russian_dictionary():
    from app.templates_store import BUILTIN
    ru = load("ru.json")
    for key, (name, question, _) in BUILTIN.items():
        assert ru[f"tpl.{key}.name"] == name and ru[f"tpl.{key}.question"] == question, key
