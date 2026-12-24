"""Для проверки воркера на НАСТОЯЩИХ классах docling-slim без torch и моделей: тяжёлые пакеты подменяются заглушками.

Подключается только в тестах: PYTHONPATH=tests/helpers/heavy_stubs. Конвертировать так нельзя — только строить опции и конвертер.
"""
import importlib
import sys
import warnings
from unittest.mock import MagicMock

warnings.filterwarnings("ignore")
for name in ("torch", "transformers", "accelerate", "huggingface_hub", "easyocr", "rapidocr", "onnxruntime", "numpy",
             "PIL", "cv2", "scipy", "shapely", "pandas", "lxml", "bs4", "openpyxl", "docx", "pptx", "pypdfium2",
             "docling_parse", "docling_ibm_models", "polyfactory", "typer", "rtree", "jsonlines", "marko", "pylatexenc",
             "defusedxml", "mpire", "jsonref", "tabulate", "sympy", "latex2mathml", "regex", "ocrmac", "tesserocr", "requests"):
    try:
        importlib.import_module(name)
    except Exception:  # noqa: BLE001
        sys.modules[name] = MagicMock()

if isinstance(sys.modules.get("torch"), MagicMock):
    sys.modules["torch"].__version__ = "0.0-stub"
    sys.modules["torch"].cuda.is_available.return_value = False
