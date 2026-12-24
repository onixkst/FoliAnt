"""Задачи Docling: конвертация порциями страниц и переделка страниц с принудительным OCR."""
from __future__ import annotations

import asyncio
import os
import time
from pathlib import Path
from typing import Any

from ..core.tasks import TaskContext, TaskKind
from ..ollama.client import OllamaError
from . import naming, options, quality
from .docs import sha256_file, source_state
from .worker_manager import DoclingWorker, WorkerError

HARD_TIMEOUT_FACTOR = 1.5       # жёсткий таймаут вызова воркера = таймаут документа × 1.5
DEFAULT_CALL_TIMEOUT = 3600.0   # если таймаут документа не задан: час на одну порцию — защита от зависания навсегда


class TaskAbort(Exception):
    """Остановить задачу (on_error = stop)."""


def _log_cb(ctx: TaskContext):
    return lambda level, msg: ctx.log(level if level in ("info", "warn", "error") else "info", msg)


async def _unload_ollama(svc, ctx: TaskContext, opts: dict[str, Any], caps: dict[str, Any] | None) -> None:
    """Docling на GPU и модель Ollama в VRAM мешают друг другу: выгружаем модели перед конвертацией."""
    device_gpu = opts.get("device") in ("auto", "cuda") and bool(((caps or {}).get("torch") or {}).get("cuda"))
    if not device_gpu:
        return
    try:
        ps = await svc.ollama.ps()
    except OllamaError:
        return
    if not ps:
        return
    names = ", ".join(p.get("name", "?") for p in ps)
    if opts.get("unload_ollama"):
        for p in ps:
            try:
                await svc.ollama.client.unload(p["name"])
            except OllamaError as exc:
                ctx.log("warn", f"не удалось выгрузить {p.get('name')}: {exc}")
        ctx.log("info", f"выгружены модели Ollama перед конвертацией на GPU: {names}")
    else:
        ctx.warn("VRAM_SHARED", model=names, fix={"kind": "unload_models"})


async def _ensure_ready(svc, ctx: TaskContext, opts: dict[str, Any], w: DoclingWorker) -> DoclingWorker:
    """Убедиться, что воркер жив и конвертер создан с нужными настройками (при падении воркера — перезапуск)."""
    if not w.alive:
        py, _ = svc.python()
        w = await svc.pool.restart(py, svc.worker_path(), svc.env_extra(), _log_cb(ctx))
    key = options.options_hash(opts) + "|" + str(svc.artifacts_path())
    if w.options_key != key:
        ctx.stage("prepare")
        ev = await w.init(svc.pipeline_options_for(opts))
        w.options_key = key
        svc.remember_capabilities({**(svc.capabilities or {}), **{k: v for k, v in ev["capabilities"].items() if v is not None}})
        ignored = ev.get("ignored_options") or {}
        for k, reason in ignored.items():
            ctx.warn("DOCLING_OPTION_IGNORED", option=k, reason=str(reason)[:200])
        ctx.log("info", f"docling initialized in {ev.get('seconds')} s, applied: {sorted(ev.get('applied_options', {}))}")
    return w


def _call_timeout(opts: dict[str, Any]) -> float:
    t = opts.get("document_timeout")
    return float(t) * HARD_TIMEOUT_FACTOR + 30 if t else DEFAULT_CALL_TIMEOUT


class _FileProgress:
    """Состояние порционной конвертации одного файла (и контрольная точка)."""

    def __init__(self, ctx: TaskContext, key: str):
        self.ctx, self.key = ctx, key
        saved = ctx.checkpoints("file:").get(f"file:{key}") or {}
        self.done_to: int = int(saved.get("done_to", 0))
        self.chars: dict[int, int] = {int(k): v for k, v in (saved.get("chars") or {}).items()}
        self.garbage: dict[int, float] = {int(k): v for k, v in (saved.get("garbage") or {}).items()}
        self.paginated: bool = saved.get("paginated", True)

    def save(self) -> None:
        self.ctx.save_checkpoint(f"file:{self.key}", {"done_to": self.done_to, "chars": self.chars,
                                                      "garbage": self.garbage, "paginated": self.paginated})


async def _convert_file(svc, ctx: TaskContext, w: DoclingWorker, opts: dict[str, Any], item: dict[str, Any], stem: str,
                        out_dir: Path, idx: int, total_files: int, portion: int, use_portions: bool
                       ) -> tuple[dict[str, Any], DoclingWorker]:
    src = item["path"]
    md_path, part = out_dir / f"{stem}.md", out_dir / f"{stem}.md.part"
    name = Path(src).name
    ctx.set_current(f"{name}\n→ {md_path}")
    ctx.stage("convert", name=name, n=idx + 1, total=total_files)
    # страниц в файле: из списка (pypdfium2) либо у воркера
    pages_total = item.get("pages")
    if pages_total is None and src.lower().endswith(".pdf"):
        try:
            pages_total = await w.count_pages(src)
        except WorkerError:
            pages_total = None
    units = pages_total or 1
    ranges: list[list[int] | None]
    if use_portions and pages_total:
        step = max(1, portion)
        ranges = [[a, min(a + step - 1, pages_total)] for a in range(1, pages_total + 1, step)]
    else:
        ranges = [None]
    prog = _FileProgress(ctx, item["path"])
    if prog.done_to and not part.exists():      # контрольная точка есть, а частичного файла нет — начинаем заново
        prog.done_to, prog.chars, prog.garbage, prog.paginated = 0, {}, {}, True
    if prog.done_to:
        ctx.log("info", f"resume {name}: pages up to {prog.done_to} are already converted")
        ctx.skip(prog.done_to, prog.done_to)
    elif part.exists():
        part.unlink()
    if not prog.done_to:
        part.write_text(f"# {stem}\n\n", encoding="utf-8")
    extra_out = {f: str(out_dir / f"{stem}.{ 'txt' if f == 'text' else f}") for f in opts["output_formats"] if f != "md"}
    t_file = time.monotonic()
    for rng in ranges:
        if rng is not None and rng[1] <= prog.done_to:
            continue
        await ctx.checkpoint()
        label = f"{name}" + (f" · {rng[0]}–{rng[1]}" if rng else "")
        ctx.set_label(label)
        ctx.set_current(f"{name}\n{'pages ' + str(rng[0]) + '-' + str(rng[1]) if rng else 'whole document'}")
        for attempt in (1, 2):
            try:
                ev = await w.convert(f"{idx}:{rng[0] if rng else 0}", src, rng, extra_out=extra_out if rng is None else None,
                                     timeout=_call_timeout(opts))
                break
            except WorkerError as exc:
                if exc.code == "worker_died" and attempt == 1:
                    ctx.log("warn", f"worker died on {label}, restarting once")
                    w = await _ensure_ready(svc, ctx, opts, w)
                    continue
                raise
        md_by_page = {int(k): v for k, v in ev["markdown_by_page"].items()}
        paginated = bool(ev.get("paginated", True))
        prog.paginated = paginated
        with part.open("a", encoding="utf-8") as fh:
            for p in sorted(md_by_page):
                text = md_by_page[p]
                if not text.strip():
                    continue                         # пустые страницы в .md не пишутся (как в convert_folder.py)
                fh.write((f"[Стр. {p}]\n\n" if paginated else "") + text.strip() + "\n\n")
        for k, v in (ev.get("stats", {}).get("chars_by_page") or {}).items():
            prog.chars[int(k)] = v
        for k, v in (ev.get("stats", {}).get("garbage_by_page") or {}).items():
            prog.garbage[int(k)] = v
        for note in ev.get("notes") or []:
            if note == "no_page_no":
                ctx.warn("DOCLING_NO_PAGE_NO")
        prog.done_to = rng[1] if rng else max(md_by_page) if md_by_page else 1
        prog.save()
        n_pages = (rng[1] - rng[0] + 1) if rng else units
        ctx.advance(n_pages, n_pages, label=label, seconds=ev.get("seconds"))
        ctx.stage("save", name=name)
    # --- готово: .part → .md, запись в docs, отчёт качества
    os.replace(part, md_path)
    st = os.stat(src)
    qrep = quality.analyze(prog.chars, prog.garbage, min_chars=svc.settings.get("quality.min_chars"),
                           median_ratio=svc.settings.get("quality.median_ratio")) if prog.paginated else \
        {"level": "green", "pages": [], "suspicious": [], "empty": [], "total_pages": 0, "median_chars": 0, "garbage_ratio": 0}
    doc_id = svc.store.upsert(str(md_path), src_path=src, sha256=await asyncio.to_thread(sha256_file, src), src_size=st.st_size,
                              src_mtime=st.st_mtime, pages=max(prog.chars) if prog.chars else None, paginated=prog.paginated,
                              settings={"options": {k: opts[k] for k in options.PIPELINE_KEYS}, "worker": "docling"}, quality=qrep)
    ctx.counter("files")
    if qrep["empty"]:
        ctx.counter("empty_pages", len(qrep["empty"]))
    ctx.item({"doc_id": doc_id, "md": str(md_path), "src": src, "level": qrep["level"], "pages": qrep["total_pages"],
              "suspicious": len(qrep["suspicious"]), "seconds": round(time.monotonic() - t_file, 1)})
    ctx.log("info", f"{name}: done → {md_path.name}; quality {qrep['level']}, suspicious pages: {len(qrep['suspicious'])}")
    return {"doc_id": doc_id, "empty": len(qrep["empty"]), "md": str(md_path)}, w


def convert_kind(svc) -> TaskKind:
    async def run(ctx: TaskContext) -> None:
        p = ctx.params
        opts = options.validate_options(p.get("options") or svc.settings.get("docling.options"))
        items: list[dict[str, Any]] = p["items"]
        only = {str(k) for k in (p.get("only_keys") or [])}
        if only:
            items = [i for i in items if i["path"] in only]
        out_dir = Path(p.get("output_dir") or svc.output_dir())
        out_dir.mkdir(parents=True, exist_ok=True)
        ctx.set_stages([("prepare", "stage.docling.prepare"), ("convert", "stage.docling.convert"), ("save", "stage.docling.save")])
        ctx.stage("prepare")
        py, _ = svc.python()
        if not py:
            ctx.warn("DOCLING_MISSING", level="error", fix={"kind": "open_page", "page": "settings"})
            raise RuntimeError("Docling interpreter not found")
        stems = naming.unique_names([(i["path"], naming.output_stem(i["path"], i.get("root"), opts["name_template"])) for i in items])
        w = await svc.acquire(_log_cb(ctx))
        try:
            w = await _ensure_ready(svc, ctx, opts, w)
            caps = w.capabilities or svc.capabilities or {}
            await _unload_ollama(svc, ctx, opts, {**caps, "torch": caps.get("torch") or (svc.capabilities or {}).get("torch")})
            extra = [f for f in opts["output_formats"] if f != "md"]
            portion = int(opts["portion_pages"])
            use_portions = portion > 0 and bool(caps.get("page_range")) and not extra
            if portion > 0 and not caps.get("page_range"):
                ctx.warn("DOCLING_NO_PAGE_RANGE")
            elif portion > 0 and extra:
                ctx.log("info", "extra output formats selected: converting whole documents (progress by files)")
            # план и общий объём (страницы PDF; прочие форматы — по одной единице)
            todo, skipped = [], 0
            for it in items:
                md = out_dir / f"{stems[it['path']]}.md"
                if opts["skip_existing"] and md.exists() and source_state(
                        svc.store.by_md(str(md)), it["path"], True, md_mtime=md.stat().st_mtime) in ("done", "md_newer"):
                    skipped += 1
                    ctx.log("info", f"skip (already converted): {md.name}")
                    continue
                todo.append(it)
            units = sum((it.get("pages") or 1) for it in todo)
            ctx.set_total(units or 1, unit="pages" if any(i["path"].lower().endswith(".pdf") for i in todo) else "files")
            ctx.log("info", f"{len(todo)} files to convert, {skipped} skipped, ≈ {units} pages")
            if not todo:                                  # всё уже готово: задача честно показывает 100 %
                ctx.skip(1, 1)
            empties = 0
            converted: list[str] = []
            for idx, it in enumerate(todo):
                await ctx.checkpoint()
                key = it["path"]
                if ctx.checkpoints("done:").get(f"done:{key}"):
                    ctx.skip(it.get("pages") or 1, it.get("pages") or 1)
                    continue
                try:
                    res, w = await _convert_file(svc, ctx, w, opts, it, stems[key], out_dir, idx, len(todo), portion, use_portions)
                    ctx.save_checkpoint(f"done:{key}")
                    empties += res.get("empty", 0)
                    converted.append(res["md"])
                except WorkerError as exc:
                    part = out_dir / f"{stems[key]}.md.part"
                    if part.exists():
                        part.unlink()
                    ctx.error_item(key, Path(key).name, f"{exc.code}: {exc}")
                    ctx.skip(it.get("pages") or 1, it.get("pages") or 1)
                    if exc.code in ("worker_died", "timeout"):
                        w = await _ensure_ready(svc, ctx, opts, w)
                    if opts["on_error"] == "stop":
                        raise TaskAbort(f"{Path(key).name}: {exc}") from exc
                except OSError as exc:
                    ctx.error_item(key, Path(key).name, f"io: {exc}")
                    ctx.skip(it.get("pages") or 1, it.get("pages") or 1)
                    if opts["on_error"] == "stop":
                        raise TaskAbort(str(exc)) from exc
            if empties:
                ctx.warn("PAGES_EMPTY", count=empties)
            if converted and svc.on_converted is not None:
                try:
                    svc.on_converted(converted)
                except Exception as exc:  # noqa: BLE001 — индексация не должна ронять уже готовую конвертацию
                    ctx.log("warn", f"auto index was not queued: {exc}")
        finally:
            svc.pool.release(svc.keep_warm_s())

    return TaskKind("docling.convert", run, default_title="@task.docling.convert.title", heavy=True, resumable=True,
                    supports_retry_failed=True)


def redo_kind(svc) -> TaskKind:
    """Переделать выбранные страницы с принудительным OCR и подменить в .md только секции этих страниц."""
    async def run(ctx: TaskContext) -> None:
        p = ctx.params
        doc = svc.store.get(int(p["doc_id"]))
        if doc is None:
            raise RuntimeError("document not found")
        pages = sorted({int(x) for x in p["pages"]})
        groups = quality.group_consecutive(pages)
        md_path = Path(doc["md_path"])
        src = doc["src_path"]
        if not src or not os.path.exists(src):
            raise RuntimeError("source file is missing")
        opts = options.validate_options({**(doc["settings"].get("options") or {}), **(p.get("options") or {})})
        ctx.set_stages([("prepare", "stage.docling.prepare"), ("convert", "stage.docling.convert"), ("save", "stage.docling.save")])
        ctx.set_total(len(pages), unit="pages")
        w = await svc.acquire(_log_cb(ctx))
        try:
            w = await _ensure_ready(svc, ctx, opts, w)
            caps = w.capabilities or svc.capabilities or {}
            if not caps.get("page_range"):
                ctx.warn("DOCLING_NO_PAGE_RANGE", level="error")
                raise RuntimeError("page_range is not supported by this Docling version")
            await _unload_ollama(svc, ctx, opts, {**caps, "torch": caps.get("torch") or (svc.capabilities or {}).get("torch")})
            text = md_path.read_text(encoding="utf-8")
            new_pages: dict[int, str] = {}
            chars = {x["page"]: x["chars"] for x in doc["quality"].get("pages", [])}
            garb = {x["page"]: x.get("garbage", 0.0) for x in doc["quality"].get("pages", [])}
            for a, b in groups:
                await ctx.checkpoint()
                ctx.stage("convert", name=md_path.name, n=a, total=b)
                ctx.set_label(f"{md_path.name} · {a}–{b}")
                ev = await w.convert(f"redo:{a}", src, [a, b], options_override={"force_full_page_ocr": True, "do_ocr": True},
                                     timeout=_call_timeout(opts))
                for k, v in ev["markdown_by_page"].items():
                    new_pages[int(k)] = v
                    chars[int(k)] = len(v)
                    garb[int(k)] = (ev["stats"].get("garbage_by_page") or {}).get(k, 0.0)
                ctx.advance(b - a + 1, b - a + 1, label=f"{a}–{b}", seconds=ev.get("seconds"))
            ctx.stage("save", name=md_path.name)
            md_path.write_text(quality.replace_page_sections(text, new_pages), encoding="utf-8")
            ok = {x["page"] for x in doc["quality"].get("pages", []) if x.get("ok")}
            rep = quality.analyze(chars, garb, min_chars=svc.settings.get("quality.min_chars"),
                                  median_ratio=svc.settings.get("quality.median_ratio"), ok_pages=ok)
            svc.store.update_quality(doc["id"], rep)
            ctx.counter("pages", len(pages))
            ctx.log("info", f"{md_path.name}: pages {pages} redone with forced OCR; suspicious left: {len(rep['suspicious'])}")
            ctx.item({"doc_id": doc["id"], "level": rep["level"], "suspicious": len(rep["suspicious"])})
        finally:
            svc.pool.release(svc.keep_warm_s())

    return TaskKind("docling.redo_pages", run, default_title="@task.docling.redo.title", heavy=True, resumable=False)
