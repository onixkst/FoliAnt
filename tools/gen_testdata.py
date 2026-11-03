#!/usr/bin/env python3
"""Генерация синтетических тестовых документов и образцов вывода (tests/data/).

Все материалы выдуманные. Нужен reportlab (только для разработки): pip install reportlab.
Результат коммитится, так что повторный запуск нужен лишь при изменении генератора.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "tests" / "data"

FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "C:/Windows/Fonts/arial.ttf",
    "/Library/Fonts/Arial.ttf",
]

RU_PAGES = [
    ["Руководство по настройке узла связи", "Раздел 1. Общие сведения",
     "Узел связи предназначен для обмена данными между модулями измерения и контроллером.",
     "Питание узла осуществляется от источника напряжением 5 В; потребляемый ток не превышает 120 мА.",
     "Перед началом работы убедитесь, что кабель питания надёжно закреплён в разъёме."],
    ["Раздел 2. Регистры управления",
     "Регистр REG_0x1F задаёт режим работы узла: значение 0 — ожидание, значение 1 — измерение.",
     "Регистр REG_0x20 содержит порог срабатывания защиты; значение по умолчанию равно 200.",
     "Запись в регистры допустима только после снятия сигнала сброса."],
    ["Раздел 3. Интерфейс I2C",
     "Узел поддерживает шину I2C со скоростью 100 кГц и 400 кГц; адрес устройства задаётся перемычками.",
     "При скорости 400 кГц длина кабеля не должна превышать 30 сантиметров.",
     "Если устройство не отвечает, проверьте подтягивающие резисторы линий SDA и SCL."],
    ["Раздел 4. Режимы энергосбережения",
     "В режиме сна потребление снижается до 2 мА, а время выхода из сна составляет 15 миллисекунд.",
     "Для перехода в режим сна запишите значение 2 в регистр REG_0x1F.",
     "Не отключайте питание во время записи в энергонезависимую память."],
    ["Раздел 5. Диагностика неисправностей",
     "Код ошибки E07 означает отсутствие связи с датчиком температуры.",
     "Код ошибки E12 означает превышение порога тока; проверьте нагрузку и значение регистра REG_0x20.",
     "После устранения причины сбросьте ошибку командой CLEAR."],
    ["Раздел 6. Гарантийные обязательства",
     "Гарантийный срок эксплуатации составляет 24 месяца со дня продажи изделия.",
     "Гарантия не распространяется на изделия с механическими повреждениями корпуса."],
]
EN_PAGES = [
    ["Node Integration Guide", "Chapter 1. Overview",
     "The communication node exchanges data between measurement modules and the main controller.",
     "Supply voltage is 5 V and the supply current does not exceed 120 mA."],
    ["Chapter 2. Control registers",
     "Register REG_0x1F selects the operating mode: value 0 is standby, value 1 is measurement.",
     "Register REG_0x20 holds the protection threshold; the default value is 200.",
     "Registers may be written only after the reset signal is released."],
    ["Chapter 3. Troubleshooting",
     "Error code E07 means the temperature sensor is not responding.",
     "Error code E12 means the current threshold was exceeded; check the load and register REG_0x20."],
    ["Chapter 4. Warranty",
     "The warranty period is 24 months from the date of purchase.",
     "The warranty does not cover housings with mechanical damage."],
]
MIX_PAGES = [
    ["Mixed document / Смешанный документ",
     "Эта страница на русском языке: параметр BAUD_RATE задаёт скорость обмена, по умолчанию 9600.",
     "This page is in English: the BAUD_RATE parameter sets the exchange speed, 9600 by default."],
    ["Page two / Страница вторая", "Параметр PARITY принимает значения NONE, EVEN, ODD.",
     "The PARITY parameter accepts NONE, EVEN and ODD."],
    [],  # «сканированная» пустая страница
]


def make_pdf(path: Path, pages: list[list[str]], font_path: str) -> None:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.pdfgen import canvas

    pdfmetrics.registerFont(TTFont("TestFont", font_path))
    path.parent.mkdir(parents=True, exist_ok=True)
    c = canvas.Canvas(str(path), pagesize=A4, invariant=True)  # invariant: воспроизводимый вывод
    w, h = A4
    for lines in pages:
        y = h - 70
        for i, line in enumerate(lines):
            c.setFont("TestFont", 16 if i == 0 else 11)
            c.drawString(60, y, line)
            y -= 30 if i == 0 else 20
        c.showPage()
    c.save()


def make_md(path: Path, name: str, pages: list[list[str]], markers: bool = True) -> None:
    parts = [f"# {name}"]
    for n, lines in enumerate(pages, 1):
        body = "\n\n".join(lines)
        if not body:
            continue          # пустые страницы в .md не попадают (как в convert_folder.py)
        parts.append((f"[Стр. {n}]\n\n" if markers else "") + body)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n\n".join(parts) + "\n", encoding="utf-8")


SMI = {
    "nvidia_smi_8gb.csv": "NVIDIA GeForce RTX 4060, 8188, 7015\n",
    "nvidia_smi_12gb.csv": "NVIDIA RTX A2000 12GB, 12282, 11320\n",
    "nvidia_smi_two_gpus.csv": "NVIDIA GeForce RTX 4060, 8188, 7015\nNVIDIA RTX A2000 12GB, 12282, 11320\n",
    "nvidia_smi_failed.txt": "NVIDIA-SMI has failed because it couldn't communicate with the NVIDIA driver. "
                             "Make sure that the latest NVIDIA driver is installed and running.\n",
    "nvidia_smi_not_found.txt": "'nvidia-smi' is not recognized as an internal or external command,\n"
                                "operable program or batch file.\n",
}
PS = {
    "ollama_ps_empty.json": {"models": []},
    "ollama_ps_gpu.json": {"models": [{
        "name": "qwen3:8b", "model": "qwen3:8b", "size": 6_800_000_000, "size_vram": 6_800_000_000,
        "digest": "abc", "expires_at": "2026-01-01T12:05:00Z", "context_length": 8192}]},
    "ollama_ps_partial_cpu.json": {"models": [{
        "name": "gemma3:12b", "model": "gemma3:12b", "size": 11_000_000_000, "size_vram": 7_400_000_000,
        "digest": "def", "expires_at": "2026-01-01T12:05:00Z", "context_length": 8192}]},
}


def main() -> int:
    font = next((f for f in FONT_CANDIDATES if Path(f).exists()), None)
    if font is None:
        print("Не найден шрифт с кириллицей (DejaVuSans/Arial)", file=sys.stderr)
        return 1
    make_pdf(OUT / "pdf" / "ru_manual.pdf", RU_PAGES, font)
    make_pdf(OUT / "pdf" / "en_guide.pdf", EN_PAGES, font)
    make_pdf(OUT / "pdf" / "sub" / "mixed.pdf", MIX_PAGES, font)
    make_md(OUT / "md" / "ru_manual.md", "ru_manual", RU_PAGES)
    make_md(OUT / "md" / "en_guide.md", "en_guide", EN_PAGES)
    make_md(OUT / "md" / "sub__mixed.md", "sub__mixed", MIX_PAGES)
    make_md(OUT / "md" / "no_markers.md", "no_markers", EN_PAGES, markers=False)
    samples = OUT / "samples"
    samples.mkdir(parents=True, exist_ok=True)
    for name, text in SMI.items():
        (samples / name).write_text(text, encoding="utf-8")
    for name, obj in PS.items():
        (samples / name).write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    # /api/tags, /api/show — берём из заглушки, чтобы образцы и заглушка не расходились
    sys.path.insert(0, str(ROOT / "tools"))
    import fake_ollama as fo  # noqa: E402
    tags = {"models": [{"name": n, "model": n, "size": s["size"], "details": fo.show_payload(n, s)["details"]}
                       for n, s in fo.MODELS.items()]}
    (samples / "ollama_tags.json").write_text(json.dumps(tags, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for name in ("qwen3:8b", "nomic-embed-text:latest"):
        fn = "ollama_show_" + name.split(":")[0].replace("-", "_") + ".json"
        (samples / fn).write_text(json.dumps(fo.show_payload(name, fo.MODELS[name]), ensure_ascii=False, indent=2) + "\n",
                                  encoding="utf-8")
    print("tests/data готов")
    return 0


if __name__ == "__main__":
    sys.exit(main())
