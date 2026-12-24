#!/usr/bin/env python3
"""Собрать значок приложения `static/img/icon.ico` из PNG (по умолчанию `static/img/icon.png`, лучше 512×512 с прозрачностью).

  python tools/make_icons.py                       # пересобрать icon.ico из icon.png
  python tools/make_icons.py my_logo.png           # взять другой исходник и обновить icon.png и icon.ico

Нужен Pillow (`pip install -r requirements-dev.txt`). Векторный логотип `static/img/logo.svg` (боковая панель, вкладка браузера) правится отдельно.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
IMG = ROOT / "static" / "img"
ICO_SIZES = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]


def build(source: Path, png_out: Path = IMG / "icon.png", ico_out: Path = IMG / "icon.ico") -> Path:
    from PIL import Image

    with Image.open(source) as src:
        img = src.convert("RGBA")
    if img.width != img.height:
        raise ValueError(f"значок должен быть квадратным, а не {img.width}×{img.height}")
    if img.width < 256:
        raise ValueError("исходник меньше 256×256 — значок получится размытым")
    if source.resolve() != png_out.resolve():
        img.save(png_out)
    img.save(ico_out, sizes=ICO_SIZES)
    return ico_out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("source", nargs="?", type=Path, default=IMG / "icon.png")
    args = ap.parse_args(argv)
    try:
        out = build(args.source)
    except (OSError, ValueError, ImportError) as exc:
        print(f"ОШИБКА: {exc}", file=sys.stderr)
        return 1
    print(f"Готово: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
