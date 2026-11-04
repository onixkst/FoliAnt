"""Отчёт об окружении (п. 12 ТЗ): версии, ОС, GPU, модели, проверки, хвост журнала — БЕЗ содержимого документов."""
from __future__ import annotations

import os
import platform
import shutil
import sqlite3
import sys
import time
from pathlib import Path
from typing import Any

from . import APP_NAME, __version__, platform_win


def redact(text: str) -> str:
    """Домашняя папка пользователя → `~` (имя учётной записи в отчёте не нужно)."""
    home = str(Path.home())
    out = text.replace(home, "~") if home and home != "/" else text
    user = os.environ.get("USERNAME") or os.environ.get("USER")
    return out.replace(f"\\{user}\\", "\\~\\") if user and len(user) > 2 else out


def tail(path: Path, lines: int = 60) -> list[str]:
    try:
        data = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    return data[-lines:]


async def build(svc, *, log_lines: int = 60) -> str:
    out: list[str] = [f"# {APP_NAME} {__version__} — отчёт об окружении", f"время: {time.strftime('%Y-%m-%d %H:%M:%S')}", ""]
    out += ["## Система", f"ОС: {platform.platform()}", f"Python: {sys.version.split()[0]} ({sys.executable})",
            f"SQLite: {sqlite3.sqlite_version}; FTS5: {'да' if svc.db.has_fts5() else 'нет'}; схема БД: {svc.db.schema_version}",
            f"режим окна: {svc.cfg.window_mode}; демо: {svc.cfg.demo}", f"WebView2: {platform_win.webview2_version() or '—'}"]
    try:
        import webview  # type: ignore[import-not-found]
        out.append(f"pywebview: {getattr(webview, '__version__', 'установлен')}")
    except Exception:  # noqa: BLE001
        out.append("pywebview: не установлен")
    from importlib import metadata
    for lib, dist in (("fastapi", "fastapi"), ("uvicorn", "uvicorn"), ("httpx", "httpx"), ("numpy", "numpy"), ("psutil", "psutil"),
                      ("pypdfium2", "pypdfium2"), ("openpyxl", "openpyxl"), ("snowballstemmer", "snowballstemmer"), ("rapidfuzz", "RapidFuzz")):
        try:
            out.append(f"{lib}: {metadata.version(dist)}")
        except metadata.PackageNotFoundError:
            out.append(f"{lib}: нет")
    usage = shutil.disk_usage(svc.cfg.data_dir)
    out += [f"диск данных: свободно {usage.free / 2**30:.1f} ГБ из {usage.total / 2**30:.1f}", ""]

    out.append("## Ollama")
    try:
        st = await svc.ollama.status()
        out.append(f"состояние: {st.get('state')}; версия: {st.get('version')}; адрес: {st.get('url')}; запущена программой: {st.get('started_by_app')}")
        models = await svc.ollama.models(refresh=False)
        for m in models[:60]:
            out.append(f"- {m.name} [{m.kind}] {m.size / 2**30:.1f} ГБ; контекст {m.context_length}; арх. {m.architecture}; квант. {m.quantization}")
        ps = await svc.ollama.ps()
        out.append("загружено сейчас: " + (", ".join(f"{p.get('name')} (VRAM {int(p.get('size_vram') or 0) / 2**30:.1f} ГБ)" for p in ps) or "ничего"))
    except Exception as exc:  # noqa: BLE001
        out.append(f"недоступна: {type(exc).__name__}: {exc}")
    try:
        gpu = await svc.ollama.gpu()
        out.append("")
        out.append("## Видеокарта")
        if gpu.gpus:
            for g in gpu.gpus:
                out.append(f"- {g.name}: {g.total_mb / 1024:.1f} ГБ всего, {g.free_mb / 1024:.1f} ГБ свободно")
        else:
            out.append(f"не определена ({gpu.state}): {getattr(gpu, 'message', '')}")
    except Exception as exc:  # noqa: BLE001
        out.append(f"видеокарта: {type(exc).__name__}: {exc}")

    out += ["", "## Docling"]
    d = svc.docling.status()
    out += [f"интерпретатор: {d.get('python') or 'не найден'} ({d.get('python_source')})", f"воркер: {d.get('worker_state')}; офлайн: {d.get('offline')}",
            f"папка моделей: {d.get('artifacts_path') or '—'}", f"папка вывода: {d.get('output_dir')}"]
    caps = d.get("capabilities") or {}
    if caps:
        out.append(f"docling: {caps.get('docling_version') or caps.get('version') or '?'}; page_range: {caps.get('page_range')}; page_no: {caps.get('page_no')}")
        t = caps.get("torch") or {}
        out.append(f"torch: {t.get('version')}; cuda: {t.get('cuda')}; GPU: {t.get('gpus')}")
    last = d.get("last_check")
    if last:
        out.append("последний чек-лист: " + "; ".join(f"{i.get('id')}={i.get('status')}" for i in (last.get("items") or [])))
    out += ["", "## Индекс"]
    from .rag.store import IndexStore
    s = IndexStore(svc.db).summary()
    out.append(f"документов: {s['docs']}; чанков: {s['chunks']}; модели эмбеддингов: {s['models'] or '—'}")
    out += ["", "## Последние задачи"]
    for t in svc.tasks.list(limit=8):
        out.append(f"- {t['id']} {t['kind']} {t['state']} {t.get('error') or ''} ({len(t.get('warnings', []))} предупр.)")
    out += ["", f"## Журнал (последние {log_lines} строк start.log)"]
    out += tail(svc.cfg.logs_dir / "start.log", log_lines)
    return redact("\n".join(out)) + "\n"
