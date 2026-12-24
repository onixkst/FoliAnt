"""Конвертация папки с PDF в Markdown с маркерами страниц вида [Стр. N].

Запуск (из окружения, где стоит docling):
  python convert_folder.py D:\\docs D:\\docs_md --artifacts D:\\docling-models
  python convert_folder.py D:\\docs D:\\docs_md --lang ru,en --force-ocr
Уже готовые .md пропускаются, поэтому прерванную конвертацию можно запустить снова.
"""
import argparse
import sys
import time
from pathlib import Path

from docling.datamodel.base_models import InputFormat
from docling.datamodel.pipeline_options import EasyOcrOptions, PdfPipelineOptions
from docling.document_converter import DocumentConverter, PdfFormatOption

ap = argparse.ArgumentParser()
ap.add_argument("src", help="папка с PDF (ищет и во вложенных папках)")
ap.add_argument("out", help="папка для .md")
ap.add_argument("--artifacts", default=None, help="папка с моделями Docling (офлайн)")
ap.add_argument("--lang", default="ru,en", help="языки EasyOCR через запятую")
ap.add_argument("--force-ocr", action="store_true", help="распознавать все страницы заново")
ap.add_argument("--no-ocr", action="store_true", help="не запускать OCR")
a = ap.parse_args()

opts = PdfPipelineOptions(artifacts_path=a.artifacts) if a.artifacts else PdfPipelineOptions()
opts.do_ocr = not a.no_ocr
opts.ocr_options = EasyOcrOptions(lang=a.lang.split(","), force_full_page_ocr=a.force_ocr)
converter = DocumentConverter(
    format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=opts)}
)

PH = "\n\n<<<PAGEBREAK>>>\n\n"


def to_markdown(doc, title):
    parts = [f"# {title}"]
    try:
        for p in sorted(doc.pages.keys()):
            body = doc.export_to_markdown(page_no=p).strip()
            if body:
                parts.append(f"[Стр. {p}]\n\n{body}")
    except TypeError:
        # версия без параметра page_no: номера страниц могут сбиться на пустых страницах
        print("  внимание: нет page_no, использую разделитель страниц", file=sys.stderr)
        parts = [f"# {title}"]
        raw = doc.export_to_markdown(page_break_placeholder=PH)
        for i, chunk in enumerate(raw.split(PH), 1):
            if chunk.strip():
                parts.append(f"[Стр. {i}]\n\n{chunk.strip()}")
    return "\n\n".join(parts) + "\n"


src, out = Path(a.src), Path(a.out)
out.mkdir(parents=True, exist_ok=True)
pdfs = sorted(src.rglob("*.pdf")) if src.is_dir() else [src]
print(f"найдено PDF: {len(pdfs)}")

for n, pdf in enumerate(pdfs, 1):
    rel = pdf.relative_to(src).with_suffix("") if src.is_dir() else Path(pdf.stem)
    name = "__".join(rel.parts)
    target = out / f"{name}.md"
    if target.exists():
        print(f"[{n}/{len(pdfs)}] пропуск (уже есть): {target.name}")
        continue
    print(f"[{n}/{len(pdfs)}] {pdf.name}", flush=True)
    t0 = time.time()
    try:
        doc = converter.convert(str(pdf)).document
        target.write_text(to_markdown(doc, name), encoding="utf-8")
        print(f"  готово за {time.time() - t0:.0f} с -> {target.name}")
    except Exception as e:
        print(f"  ОШИБКА: {e}", file=sys.stderr)
