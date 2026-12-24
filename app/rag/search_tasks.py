"""Задачи поиска без полного скана: `search.rag` (RAG: отбор чанков → ответ модели) и `search.words` («Только точные слова»)."""
from __future__ import annotations

import asyncio
import os

from ..core.tasks import TaskContext, TaskInterrupted, TaskKind
from ..ollama import params as P
from ..ollama.client import ModelMissing, OllamaDown, OllamaError
from ..scan import citations, final as FIN, options as SO, prompts as PR
from ..scan.engine import ScanError, expand_targets
from ..scan.store import ScanStore
from . import boost
from . import options as RO
from .hybrid import embed_question
from .retrieve import Hit, retrieve
from .store import IndexStore

RAG_KIND = "search.rag"
WORDS_KIND = "search.words"


def _title_key(md: str) -> str:
    return os.path.splitext(os.path.basename(md))[0]


def _save_hits(db, task_id: str, hits: list[Hit], model: str | None) -> dict[str, int]:
    """Фрагменты → таблицы результата (документы и «находки» с оценкой и словами для подсветки)."""
    st = ScanStore(db)
    doc_idx: dict[str, int] = {}
    for h in hits:
        if h.md_path not in doc_idx:
            doc_idx[h.md_path] = len(doc_idx)
            row = IndexStore(db).doc(h.md_path)
            st.save_doc(task_id, doc_idx[h.md_path], h.md_path, h.name, int(row["chars"]) if row else 0, 3.0, 0, 0)
    for h in hits:
        st.add_finding(task_id, doc_idx[h.md_path], h.idx, h.name, h.md_path, h.page_lo, h.page_hi, h.where, h.text, model,
                       {"score": h.score, "bm25": h.bm25, "src": h.src, "terms": h.terms, "fused": h.fused})
    return doc_idx


def _scope_ids(store: IndexStore, ctx: TaskContext, emb_model: str | None) -> tuple[list[str], list[int], int]:
    p = ctx.params
    so = SO.validate(p.get("scan"))
    files = expand_targets(p.get("targets") or [], so["glob"], so["recursive"])
    if not files:
        raise ScanError("no files match the targets and mask")
    paths = [str(f) for f in files]
    ids = store.doc_ids_for(paths)
    usable: list[str] = []
    for md in paths:
        row = store.doc(md)
        if md in ids and (emb_model is None or (row and row["emb_model"] == emb_model and not store.null_embeddings(row["id"]))):
            usable.append(md)
    missing = len(paths) - len(usable)
    return usable, [ids[m] for m in usable], missing


def words_kind(db) -> TaskKind:
    store = IndexStore(db)

    async def runner(ctx: TaskContext) -> None:
        p = ctx.params
        rag = RO.validate(p.get("rag"))
        ctx.set_stages([("retrieve", "stage.search.retrieve")])
        ctx.stage("retrieve")
        usable, ids, missing = _scope_ids(store, ctx, None)
        if missing:
            ctx.warn("INDEX_STALE", missing=missing, stale=0, level="warn" if usable else "error")
        if not ids:
            raise ScanError("index is not built for the selected documents")
        hits, q = await asyncio.to_thread(
            retrieve, store, doc_ids=ids, question=p["question"], qvec=None, model=None, top_k=rag["words_limit"],
            use_fts=True, fts_mode=rag["words_match"], fts_only=True)
        _save_hits(db, ctx.task_id, hits, None)
        ctx.set_total(1, unit="items")
        ctx.advance(1, label=p["question"][:60])
        ctx.counter("found", len(hits))
        ScanStore(db).save_result(ctx.task_id, p["question"], "words", "", "", {"mode": "words", "terms": q.terms},
                                  {"findings": len(hits), "docs": len(ids), "match": rag["words_match"]})

    return TaskKind(WORDS_KIND, runner, "@task.search_words", heavy=False, resumable=False, supports_retry_failed=False)


def _assemble(hits: list[Hit], budget: int) -> tuple[list[Hit], int]:
    """Чанки по убыванию релевантности, пока помещаются в бюджет контекста; остальные отбрасываются (их число — в предупреждение)."""
    used: list[Hit] = []
    size = 0
    for h in hits:
        add = len(h.text) + len(h.name) + 40
        if used and size + add > budget:
            continue
        if not used and add > budget:
            h = Hit(**{**h.__dict__, "text": h.text[:max(200, budget - len(h.name) - 40)]})
        used.append(h)
        size += add
    return used, len(hits) - len(used)


def rag_kind(ollama, db) -> TaskKind:
    store = IndexStore(db)
    st = ScanStore(db)

    async def runner(ctx: TaskContext) -> None:
        p = ctx.params
        rag = RO.validate(p.get("rag"))
        so = SO.validate(p.get("scan"))
        model = p.get("embed_model") or ""
        llm = p.get("llm") or ""
        params = P.validate_params(p.get("params"))
        prompts = PR.merged(so["prompts"])
        use_llm = not rag["no_llm"]
        ctx.set_stages([("retrieve", "stage.search.retrieve")] + ([("answer", "stage.search.answer")] if use_llm else []))
        ctx.stage("retrieve")
        try:
            await ollama.models(refresh=True)
        except OllamaDown as exc:
            raise TaskInterrupted("ollama_down", str(exc)) from exc
        for name in ([model] + ([llm] if use_llm else [])):
            if ollama.catalog.get(name) is None:
                raise ScanError(f"model not found: {name}")
        usable, ids, missing = _scope_ids(store, ctx, model)
        if missing:
            ctx.warn("INDEX_STALE", missing=missing, stale=0, level="warn" if usable else "error")
        if not ids:
            raise ScanError("index is not built for the selected documents")
        ctx.set_total(2 if use_llm else 1, unit="items")
        qp, _ = RO.prefixes(rag, model)
        boost_llm = llm
        try:
            query_text = p["question"]
            if rag["hyde"] and boost_llm:
                hyp = await boost.hypothetical_answer(ollama, boost_llm, p["question"], params)
                ctx.log("info", f"HyDE: {'hypothetical answer added to the query' if hyp else 'no answer, searching by the question only'}")
                query_text = f"{p['question']}\n{hyp}" if hyp else query_text
            qvec = await embed_question(ollama.client, model, query_text, qp)
        except OllamaDown as exc:
            raise TaskInterrupted("ollama_down", str(exc)) from exc
        except OllamaError as exc:
            raise ScanError(f"embedding failed: {exc}") from exc
        pool = max(rag["top_k"], rag["rerank_pool"]) if rag["rerank"] and (rag["rerank_model"] or boost_llm) else rag["top_k"]
        hits, q = await asyncio.to_thread(
            retrieve, store, doc_ids=ids, question=p["question"], qvec=qvec, model=model, top_k=pool, threshold=rag["threshold"],
            use_fts=rag["use_fts"], fts_weight=rag["fts_weight"], fts_mode="any", neighbors=rag["neighbors"])
        if rag["rerank"] and len(hits) > 1 and (rag["rerank_model"] or boost_llm):
            try:
                hits, ok = await boost.rerank(ollama, rag["rerank_model"] or boost_llm, p["question"], hits, rag["top_k"], params)
            except OllamaDown as exc:
                raise TaskInterrupted("ollama_down", str(exc)) from exc
            ctx.log("info", "rerank: " + ("chunks reordered by the model" if ok else "model answer was unusable, original order kept"))
        ctx.advance(1, label="retrieve")
        ctx.counter("found", len(hits))
        final_text, final_info = "", {"mode": "rag", "terms": q.terms}
        used: list[Hit] = []
        if hits and use_llm:
            await ctx.checkpoint()
            ctx.stage("answer")
            cpt = 3.0
            overhead = len(p["question"]) + sum(len(prompts[k]) for k in ("rag_system", "rag_user"))
            budget = FIN.final_budget_chars(int(params["num_ctx"]), so["final_num_predict"], overhead, cpt)
            used, dropped = _assemble(hits, budget)
            if dropped:
                ctx.warn("RAG_CONTEXT_CLIPPED", dropped=dropped, used=len(used))
            chunks_txt = "\n\n".join(f"[{h.name}{', ' + h.where if h.where else ''}] {h.text}" for h in used)
            msgs = PR.build_rag(prompts, question=p["question"], chunks=chunks_txt, lang_mode=so["answer_lang"],
                                lang_custom=so["answer_lang_custom"], no_think=so["no_think"])
            info = ollama.catalog.get(llm)
            req = P.build_request({**params, "num_predict": so["final_num_predict"]}, capabilities=info.capabilities if info else None)
            try:
                res = await ollama.client.chat(llm, msgs, options=req["options"], think=req.get("think"),
                                               keep_alive=req.get("keep_alive"), stream=True, on_token=lambda d: ctx.stream(d))
            except OllamaDown as exc:
                raise TaskInterrupted("ollama_down", str(exc)) from exc
            except ModelMissing as exc:
                raise ScanError(str(exc)) from exc
            except OllamaError as exc:
                ctx.error_item("answer", "answer", str(exc))
                res = None
            if res is not None:
                final_text = res.content
                if so["citations"]:
                    cites = await asyncio.to_thread(citations.check_answer, final_text, "\n".join(h.text for h in used), so["citations_threshold"])
                    cs = citations.summarize(cites)
                    final_info["cites"] = cs
                    for k, name in (("ok", "quotes_ok"), ("near", "quotes_near"), ("bad", "quotes_bad")):
                        if cs[k]:
                            ctx.counter(name, cs[k])
                    if cs["bad"]:
                        ctx.warn("CITATIONS_UNVERIFIED", n=cs["bad"], ok=cs["ok"], near=cs["near"])
            ctx.advance(1, label="answer")
        _save_hits(db, ctx.task_id, hits, model)
        final_info.update(used=len(used), retrieved=len(hits), llm=use_llm)
        st.save_result(ctx.task_id, p["question"], "rag", llm if use_llm else "", final_text, final_info,
                       {"findings": len(hits), "docs": len(ids), "num_ctx": int(params["num_ctx"]), "top_k": rag["top_k"]})
        if rag["unload_after"]:
            for name in {model, llm if use_llm else ""} - {""}:
                try:
                    await asyncio.shield(ollama.client.unload(name))
                except (OllamaError, asyncio.CancelledError, OSError):
                    pass

    def restart(params: dict) -> dict:
        return dict(params)

    return TaskKind(RAG_KIND, runner, "@task.search_rag", heavy=True, resumable=False, supports_retry_failed=False)
