"""Задача `index.build` — построение и обновление индекса (чанки + FTS5 [+ эмбеддинги]) инкрементально."""
from __future__ import annotations

import asyncio
from pathlib import Path

import numpy as np

from ..core.tasks import TaskContext, TaskInterrupted, TaskKind
from ..docling.docs import sha256_file
from ..ollama.client import ModelMissing, OllamaDown, OllamaError
from ..scan.engine import expand_targets, read_text
from . import options as RO
from .chunks import make_chunks
from .store import IndexStore, normalize_rows

KIND = "index.build"
RETRY_PAUSE_S = 1.5


class IndexError_(Exception):
    pass


def _prepare_doc(store: IndexStore, path: Path, size: int, ov: int):
    text, bad = read_text(path)
    chunks = make_chunks(text, size, ov)
    return text, bad, chunks


async def _embed_doc(ctx: TaskContext, store: IndexStore, ollama, doc_id: int, name: str, model: str, doc_prefix: str,
                     batch: int, keep_alive: str | None) -> int:
    """Досчитать недостающие эмбеддинги документа пачками. Возвращает число чанков, обработанных сейчас."""
    done = 0
    dim = 0
    store.begin_embeddings(doc_id, model, doc_prefix)
    while True:
        await ctx.checkpoint()
        rows = store.pending(doc_id, batch)
        if not rows:
            break
        inputs = [doc_prefix + r["text"] for r in rows]
        last: Exception | None = None
        res = None
        for attempt in range(2):
            try:
                res = await ollama.client.embed(model, inputs, keep_alive=keep_alive)
                break
            except OllamaDown as exc:
                raise TaskInterrupted("ollama_down", str(exc)) from exc
            except ModelMissing as exc:
                raise IndexError_(str(exc)) from exc
            except OllamaError as exc:
                last = exc
                await asyncio.sleep(RETRY_PAUSE_S)
        if res is None:
            raise IndexError_(f"{name}: {last}")
        vecs = normalize_rows(np.asarray(res.vectors, dtype=np.float32))
        dim = vecs.shape[1]
        store.set_embeddings([r["id"] for r in rows], vecs)
        done += len(rows)
        ctx.counter("chunks", len(rows))
        ctx.set_label(f"{name} · {done}")
    if dim == 0:
        row = store.db.query_one("SELECT emb FROM chunks WHERE doc_id=? AND emb IS NOT NULL LIMIT 1", (doc_id,))
        dim = len(row["emb"]) // 4 if row else 0
    store.finish_embeddings(doc_id, model, doc_prefix, dim)
    return done


def queue_after_convert(tasks, settings, md_paths: list[str]) -> dict | None:
    """Поставить в очередь обновление индекса для только что конвертированных .md (настройка `docling.auto_index`)."""
    if not md_paths or not settings.get("docling.auto_index"):
        return None
    model = str(settings.get("models.embed") or "")
    params = {"targets": list(md_paths), "glob": "*.md", "recursive": False, "rag": RO.validate(settings.get("rag.options")),
              "embed": bool(model), "embed_model": model}
    return tasks.create(KIND, params, None)


def index_kind(ollama, db) -> TaskKind:
    store = IndexStore(db)

    async def runner(ctx: TaskContext) -> None:
        p = ctx.params
        opts = RO.validate(p.get("rag"))
        model = p.get("embed_model") or None
        want_emb = bool(p.get("embed", True)) and bool(model)
        size, ov = RO.chunk_chars(opts)
        _, doc_prefix = RO.prefixes(opts, model or "")
        ctx.set_stages([("prepare", "stage.index.prepare"), ("chunk", "stage.index.chunk"), ("embed", "stage.index.embed")])
        ctx.stage("prepare")
        files = await asyncio.to_thread(expand_targets, p.get("targets") or [], p.get("glob") or "*.md", bool(p.get("recursive", True)))
        if not files:
            raise RuntimeError("no files match the targets and mask")
        if want_emb:
            try:
                await ollama.models(refresh=True)
            except OllamaDown as exc:
                raise TaskInterrupted("ollama_down", str(exc)) from exc
            info = ollama.catalog.get(model)
            if info is None:
                raise RuntimeError(f"embedding model not found: {model}")
            if info.context_length and size / RO.CPT_EMBED > info.context_length * 0.95:
                ctx.warn("EMBED_CHUNK_TOO_LONG", model=model, chunk_tokens=int(size / RO.CPT_EMBED), ctx=info.context_length)
        states = [await asyncio.to_thread(store.state_of, f, size, ov, model if want_emb else None, doc_prefix) for f in files]
        todo = [(f, s) for f, s in zip(files, states) if s.state != "fresh"]
        ctx.log("info", f"files: {len(files)}, to index: {len(todo)}; chunk={size}/{ov} chars; embeddings={model if want_emb else 'off'}")
        weight = sum(max(1, s.chars or f.stat().st_size) for f, s in todo) or 1
        ctx.set_total(len(files), weight + sum(1 for f, s in zip(files, states) if s.state == "fresh"), unit="files")
        bad: list[str] = []
        failed = 0
        for f, s in zip(files, states):
            await ctx.checkpoint()
            if s.state == "fresh":
                ctx.skip(1, 1)
                continue
            w = max(1, s.chars or f.stat().st_size)
            ctx.set_current(f.name)
            doc_id = s.doc_id
            try:
                if s.state in ("missing", "changed", "params", "unreadable"):
                    ctx.stage("chunk", name=f.name)
                    text, was_bad, chunks = await asyncio.to_thread(_prepare_doc, store, f, size, ov)
                    if was_bad:
                        bad.append(f.name)
                    sha = await asyncio.to_thread(sha256_file, f)
                    doc_id = await asyncio.to_thread(store.replace_doc, f, text, sha, size, ov, chunks)
                    ctx.counter("docs")
                elif s.state == "model":
                    await asyncio.to_thread(store.drop_embeddings, doc_id)
                if want_emb and doc_id is not None:
                    ctx.stage("embed", name=f.name)
                    await _embed_doc(ctx, store, ollama, doc_id, f.name, model, doc_prefix, opts["batch"], "5m")
            except IndexError_ as exc:
                failed += 1
                ctx.error_item(str(f), f.name, str(exc))
            ctx.advance(1, w, label=f.name)
        if bad:
            ctx.warn("SCAN_BAD_UTF8", n=len(bad), names=", ".join(bad[:5]))
        ctx.metrics(files=len(files), indexed=len(todo) - failed)
        if want_emb and opts["unload_after"]:
            try:
                await ollama.client.unload(model)
            except OllamaError:
                pass

    return TaskKind(KIND, runner, "@task.index_build", heavy=True, resumable=True, supports_retry_failed=False)
