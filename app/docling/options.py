"""Настройки конвертации Docling (п. 6.2 ТЗ) и их доступность в установленной версии (интроспекция, п. 6.1).

Статический список — запасной: если воркер ещё не опрошен, показываем всё, а при запуске воркер сообщает, что применил,
а что проигнорировал («недоступно в вашей версии»).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

OCR_ENGINES = ("auto", "easyocr", "rapidocr", "tesseract", "tesseract_cli", "ocrmac")
OUTPUT_FORMATS = ("md", "json", "html", "text", "doctags")
DEVICES = ("auto", "cpu", "cuda")
TABLE_MODES = ("fast", "accurate")
ON_ERROR = ("skip", "stop")
DEFAULT_LANGS = ["ru", "en"]


class OptionError(ValueError):
    def __init__(self, code: str, key: str, message: str = ""):
        super().__init__(message or f"{key}: {code}")
        self.code = code
        self.key = key


@dataclass(frozen=True)
class OptDef:
    key: str
    type: str                       # bool | int | float | enum | strlist | str
    default: Any
    group: str                      # ocr | accel | tables | enrich | images | output | job
    options: tuple[str, ...] | None = None
    min: float | None = None
    max: float | None = None
    nullable: bool = False
    heavy: bool = False             # тяжёлая функция (показывается пометка)
    requires: str | None = None     # поле PdfPipelineOptions, без которого опция недоступна в версии Docling
    job: bool = False               # настройка задачи конвертации (не передаётся Docling)

    def to_dict(self) -> dict[str, Any]:
        return {"key": self.key, "type": self.type, "default": self.default, "group": self.group,
                "options": list(self.options) if self.options else None, "min": self.min, "max": self.max,
                "nullable": self.nullable, "heavy": self.heavy, "requires": self.requires, "job": self.job}


OPTION_DEFS: tuple[OptDef, ...] = (
    OptDef("do_ocr", "bool", True, "ocr", requires="do_ocr"),
    OptDef("ocr_engine", "enum", "easyocr", "ocr", options=OCR_ENGINES, requires="ocr_options"),
    OptDef("ocr_langs", "strlist", list(DEFAULT_LANGS), "ocr", requires="ocr_options"),
    OptDef("force_full_page_ocr", "bool", False, "ocr", requires="ocr_options"),
    OptDef("device", "enum", "auto", "accel", options=DEVICES, requires="accelerator_options"),
    OptDef("num_threads", "int", None, "accel", min=1, max=256, nullable=True, requires="accelerator_options"),
    OptDef("do_tables", "bool", True, "tables", requires="do_table_structure"),
    OptDef("table_mode", "enum", "accurate", "tables", options=TABLE_MODES, requires="table_structure_options"),
    OptDef("do_formulas", "bool", False, "enrich", heavy=True, requires="do_formula_enrichment"),
    OptDef("do_code", "bool", False, "enrich", heavy=True, requires="do_code_enrichment"),
    OptDef("do_picture_classification", "bool", False, "enrich", heavy=True, requires="do_picture_classification"),
    OptDef("do_picture_description", "bool", False, "enrich", heavy=True, requires="do_picture_description"),
    OptDef("images_scale", "float", 1.0, "images", min=0.5, max=4.0, requires="images_scale"),
    OptDef("generate_page_images", "bool", False, "images", requires="generate_page_images"),
    OptDef("output_formats", "strlist", ["md"], "output"),
    OptDef("document_timeout", "int", None, "job", min=10, max=86400, nullable=True, requires="document_timeout"),
    # настройки задачи (job): не передаются Docling
    OptDef("name_template", "str", "{path}", "job", job=True),
    OptDef("portion_pages", "int", 10, "job", min=0, max=500, job=True),
    OptDef("skip_existing", "bool", True, "job", job=True),
    OptDef("on_error", "enum", "skip", "job", options=ON_ERROR, job=True),
    OptDef("unload_ollama", "bool", True, "job", job=True),
    OptDef("recursive", "bool", True, "job", job=True),
)
BY_KEY = {d.key: d for d in OPTION_DEFS}
DEFAULTS: dict[str, Any] = {d.key: d.default for d in OPTION_DEFS}
PIPELINE_KEYS = [d.key for d in OPTION_DEFS if not d.job]


def _coerce(d: OptDef, value: Any) -> Any:
    if value is None or value == "":
        if d.nullable:
            return None
        raise OptionError("required", d.key)
    if d.type == "bool":
        if isinstance(value, bool):
            return value
        raise OptionError("bad_type", d.key)
    if d.type == "enum":
        if value in (d.options or ()):
            return value
        raise OptionError("bad_option", d.key)
    if d.type == "str":
        if isinstance(value, str) and value.strip():
            return value.strip()
        raise OptionError("bad_type", d.key)
    if d.type == "strlist":
        if isinstance(value, str):
            value = [x.strip() for x in value.split(",") if x.strip()]
        if not isinstance(value, list) or not all(isinstance(x, str) and x.strip() for x in value):
            raise OptionError("bad_type", d.key)
        value = [x.strip() for x in value]
        if d.key == "output_formats":
            bad = [x for x in value if x not in OUTPUT_FORMATS]
            if bad:
                raise OptionError("bad_option", d.key, ", ".join(bad))
            value = ["md"] + [x for x in dict.fromkeys(value) if x != "md"]          # Markdown обязателен и всегда первый
        if d.key == "ocr_langs" and not value:
            raise OptionError("required", d.key)
        return value
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise OptionError("bad_type", d.key)
    if d.type == "int":
        if float(value) != int(value):
            raise OptionError("bad_type", d.key)
        v: Any = int(value)
    else:
        v = float(value)
    if d.min is not None and v < d.min:
        raise OptionError("out_of_range", d.key, f"минимум {d.min}")
    if d.max is not None and v > d.max:
        raise OptionError("out_of_range", d.key, f"максимум {d.max}")
    return v


def validate_options(opts: dict[str, Any] | None) -> dict[str, Any]:
    from . import naming
    out = dict(DEFAULTS)
    for k, v in (opts or {}).items():
        d = BY_KEY.get(k)
        if d is not None:
            out[k] = _coerce(d, v)
    err = naming.validate_template(out["name_template"])
    if err:
        raise OptionError(f"template_{err}", "name_template")
    return out


def availability(capabilities: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    """Что доступно в установленной версии: {ключ: {available, reason}}. Без интроспекции доступно всё (запасной список)."""
    caps = capabilities or {}
    fields = set(caps.get("pipeline_fields") or [])
    engines = caps.get("ocr_engines")
    out: dict[str, dict[str, Any]] = {}
    for d in OPTION_DEFS:
        ok, reason = True, None
        if fields and d.requires and d.requires not in fields:
            ok, reason = False, "field_missing"
        if d.key == "ocr_engine" and engines is not None:
            pass
        if d.key == "device" and caps.get("accelerator_devices"):
            pass
        out[d.key] = {"available": ok, "reason": reason}
    out["_ocr_engines"] = {"available": True, "engines": engines}
    return out


def pipeline_options(opts: dict[str, Any]) -> dict[str, Any]:
    """Часть опций, которая уходит воркеру (команда `init`)."""
    v = validate_options(opts)
    return {k: v[k] for k in PIPELINE_KEYS}


def options_hash(opts: dict[str, Any]) -> str:
    import hashlib
    import json
    return hashlib.sha1(json.dumps(pipeline_options(opts), sort_keys=True).encode()).hexdigest()[:12]
