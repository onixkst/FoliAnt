#!/usr/bin/env python3
"""Собрать THIRD_PARTY_LICENSES.txt: тексты лицензий пакетов Python (из program/LICENSES собранного комплекта) и файлов в static/vendor.

  python tools/build_portable.py
  python tools/gen_licenses.py --from dist/FoliAnt-setup/program/LICENSES     # → THIRD_PARTY_LICENSES.txt в корне проекта
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from app import APP_NAME  # noqa: E402

HEADER = (f"{APP_NAME} — лицензии сторонних компонентов / third-party licenses\n"
          "Сама программа не включает Docling и модели Ollama (отдельные продукты со своими лицензиями).\n"
          "The program does not bundle Docling or Ollama models (separate products with their own licenses).\n")


def sections(lic_dir: Path, vendor: Path) -> list[tuple[str, list[Path]]]:
    out: list[tuple[str, list[Path]]] = []
    for d in sorted(p for p in lic_dir.iterdir() if p.is_dir()):
        out.append((d.name, sorted(p for p in d.iterdir() if p.is_file())))
    pdf = vendor / "pdfjs"
    if pdf.exists():
        files = [pdf / "LICENSE"] + sorted((pdf / "wasm").glob("LICENSE*")) + sorted((pdf / "standard_fonts").glob("LICENSE*"))
        out.append(("pdfjs-dist 6.5.438 (static/vendor/pdfjs)", [f for f in files if f.is_file()]))
    lic = vendor / "licenses"
    if lic.exists():
        out.append(("preact / htm (static/vendor/preact-htm.js)", sorted(p for p in lic.iterdir() if p.is_file())))
    return out


def render(lic_dir: Path, vendor: Path) -> str:
    parts = [HEADER]
    for name, files in sections(lic_dir, vendor):
        parts.append("=" * 78 + f"\n{name}\n" + "=" * 78)
        for f in files:
            parts.append(f"--- {f.name} ---\n" + f.read_text(encoding="utf-8", errors="replace").strip() + "\n")
    return "\n".join(parts) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--from", dest="src", type=Path, required=True, help="папка LICENSES собранного комплекта")
    ap.add_argument("--out", type=Path, default=ROOT / "THIRD_PARTY_LICENSES.txt")
    a = ap.parse_args(argv)
    if not a.src.is_dir():
        print(f"нет папки {a.src}", file=sys.stderr)
        return 1
    text = render(a.src, ROOT / "static" / "vendor")
    a.out.write_text(text, encoding="utf-8")
    print(f"{a.out}: {len(text) // 1024} КБ")
    return 0


if __name__ == "__main__":
    sys.exit(main())
