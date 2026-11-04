"""Сравнение двух моделей (п. 8.6 ТЗ): одни и те же окна читают модель A, затем (после выгрузки A) модель B.

Каждый прогон — обычный `ScanRun` со своим ключом результатов `<id>:A` / `<id>:B`; выборка окон выбирается один раз и сохраняется
в контрольной точке, поэтому продолжение после остановки читает те же окна и не повторяет готовые.
"""
from __future__ import annotations

import asyncio
import random
import time
from typing import Any

from ..core.db import loads
from ..core.tasks import TaskContext, TaskKind
from ..ollama.client import OllamaError
from . import citations
from .engine import ScanError, ScanRun
from .store import ScanStore

KIND = "search.compare"
from .compare_options import CompareOptionError, DEFAULTS, SAMPLE_MODES, SPEC, spec, validate  # noqa: F401


def choose_sample(candidates: list[tuple[int, int]], mode: str, n: int, seed: int) -> list[tuple[int, int]]:
    """Окна выборки (документ, номер) в порядке документов: все / первые N / случайные N с зерном (воспроизводимо)."""
    ordered = sorted(candidates)
    if mode == "all" or n >= len(ordered):
        return ordered
    if mode == "first":
        return ordered[:n]
    return sorted(random.Random(seed).sample(ordered, n))


def compare_kind(ollama, db, docling=None) -> TaskKind:
    store = ScanStore(db)

    async def runner(ctx: TaskContext) -> None:
        p = ctx.params
        opt = validate(p.get("compare"))
        llm_a, llm_b = p["llm"], p["llm_b"]
        if llm_a == llm_b:
            raise RuntimeError("models A and B are the same")
        ctx.set_stages([("prepare", "stage.compare.prepare"), ("model_a", "stage.compare.model_a"), ("model_b", "stage.compare.model_b")])
        a = ScanRun(ctx, ollama, db, docling, llm=llm_a, label="A", final=opt["final"])
        b = ScanRun(ctx, ollama, db, docling, llm=llm_b, label="B", final=opt["final"])
        try:
            files = await a.prepare()
            saved = ctx.checkpoints("cmp:").get("cmp:sample")
            if saved:
                sample = [tuple(x) for x in saved["windows"]]
            else:
                jobs = await a.all_jobs()
                cand = [(d, j[0]) for d, js in jobs.items() for j in js if j[1] == 0]
                sample = choose_sample(cand, opt["sample_mode"], opt["n"], opt["seed"])
                ctx.save_checkpoint("cmp:sample", {"windows": sample, "candidates": len(cand), **{k: opt[k] for k in ("sample_mode", "n", "seed")}})
            keep = set(sample)
            by_doc: dict[int, list[tuple[int, int, int, int]]] = {}
            for d, js in (await a.all_jobs()).items():
                sel = [j for j in js if (d, j[0]) in keep and j[1] == 0]
                if sel:
                    by_doc[d] = sel
            weight = sum(e - s for js in by_doc.values() for _, _, s, e in js)
            ctx.set_total(2 * len(sample), 2 * weight, unit="windows")
            a.sample_n = b.sample_n = len(sample)
            ctx.log("info", f"compare: {llm_a} vs {llm_b}; windows {len(sample)} of {len(keep)} sampled ({opt['sample_mode']})")
            for run, stage in ((a, "model_a"), (b, "model_b")):
                ctx.stage(stage, model=run.llm)
                if run is b:
                    await b.prepare_adopting(a)
                t0 = time.monotonic()
                await run.scan_jobs(by_doc)
                await run.finish(files, time.monotonic() - t0)
                if run is a and opt["unload_between"]:       # на 8 ГБ две модели вместе не помещаются (п. 8.6)
                    try:
                        await ollama.client.unload(llm_a)
                    except OllamaError:
                        pass
            store.save_result(ctx.task_id, p["question"], "compare", f"{llm_a} | {llm_b}", "",
                              {"mode": "compare", "a": llm_a, "b": llm_b, "sample": len(sample), "candidates": len(keep)},
                              {"windows": len(sample), "llm_a": llm_a, "llm_b": llm_b})
        except ScanError as exc:
            raise RuntimeError(str(exc)) from exc
        finally:
            for run in (a, b):
                await run.unload_models()

    def restart(params: dict) -> dict:
        return {k: v for k, v in params.items() if k not in ("retry", "only_keys")}

    return TaskKind(KIND, runner, "@task.search_compare", heavy=True, resumable=True, supports_retry_failed=False, retry_params=restart)


# ------------------------------------------------------------------------------------------------------------------
def _side_rows(db, key: str) -> tuple[dict[tuple[int, int], dict], dict[tuple[int, int], dict]]:
    st = ScanStore(db)
    wins = {(w["doc_idx"], w["idx"]): w for w in st.windows(key) if w["sub"] == 0}
    finds = {(f["doc_idx"], f["idx"]): f for f in st.findings(key)}
    return wins, finds


def _similarity(x: str, y: str) -> float:
    a, b = citations.normalize(x)[:3000], citations.normalize(y)[:3000]
    if not a or not b:
        return 0.0
    if citations._fuzz is not None:
        return citations._fuzz.ratio(a, b) / 100.0
    from difflib import SequenceMatcher
    return SequenceMatcher(None, a, b, autojunk=False).ratio()


def _metrics(db, tid: str, label: str, wins: dict, finds: dict) -> dict[str, Any]:
    res = ScanStore(db).result(f"{tid}:{label}") or {}
    stat = res.get("stat", {})
    q_ok = sum(f["q_ok"] for f in finds.values())
    q_near = sum(f["q_near"] for f in finds.values())
    q_bad = sum(f["q_bad"] for f in finds.values())
    checked = q_ok + q_near + q_bad
    secs = sum(w["seconds"] or 0 for w in wins.values())
    return {"model": res.get("llm") or "", "windows": len(wins), "found": len(finds),
            "seconds": round(secs, 2), "sec_per_window": round(secs / len(wins), 2) if wins else None,
            "tokens_per_s": stat.get("tokens_per_s"), "eval_tokens": stat.get("eval_tokens"), "prompt_tokens": stat.get("prompt_tokens"),
            "quotes": {"ok": q_ok, "near": q_near, "bad": q_bad}, "verified_pct": round(100 * (q_ok + q_near) / checked) if checked else None,
            "truncated": sum(1 for w in wins.values() if w["truncated"]), "errors": sum(1 for w in wins.values() if w["status"] == "error"),
            "final_seconds": stat.get("final_seconds"), "final_text": res.get("final_text", ""), "final": res.get("final", {}),
            "total_seconds": round(secs + (stat.get("final_seconds") or 0), 2)}


def build_report(db, tid: str) -> dict[str, Any]:
    """Сводка сравнения: метрики по сторонам, согласие по окнам, итоговые ответы."""
    st = ScanStore(db)
    wa, fa = _side_rows(db, f"{tid}:A")
    wb, fb = _side_rows(db, f"{tid}:B")
    docs = {d["doc_idx"]: d for d in st.docs(f"{tid}:A")}
    rows: list[dict[str, Any]] = []
    counts = {"both": 0, "only_a": 0, "only_b": 0, "none": 0, "error": 0}
    sims: list[float] = []
    for key in sorted(set(wa) | set(wb)):
        a_w, b_w, a_f, b_f = wa.get(key), wb.get(key), fa.get(key), fb.get(key)
        err = (a_w and a_w["status"] == "error") or (b_w and b_w["status"] == "error")
        cls = "error" if err else "both" if a_f and b_f else "only_a" if a_f else "only_b" if b_f else "none"
        if not a_w or not b_w:
            cls = "pending"
        else:
            counts[cls] += 1
        sim = _similarity(a_f["text"], b_f["text"]) if (a_f and b_f) else None
        if sim is not None:
            sims.append(sim)
        d = docs.get(key[0]) or {}
        base = a_f or b_f
        w_any = a_w or b_w

        def side(w, f):
            return None if w is None else {"status": w["status"], "seconds": w["seconds"], "eval_tokens": w["eval_tokens"],
                                           "prompt_tokens": w["prompt_tokens"], "truncated": bool(w["truncated"]), "error": w["error"],
                                           "text": f["text"] if f else "", "q_ok": f["q_ok"] if f else 0, "q_near": f["q_near"] if f else 0,
                                           "q_bad": f["q_bad"] if f else 0, "id": f["id"] if f else None}
        rows.append({"doc_idx": key[0], "idx": key[1], "doc": d.get("name", ""), "md_path": d.get("md_path", ""),
                     "where": (base or {}).get("where", ""), "page_lo": (base or {}).get("page_lo"), "page_hi": (base or {}).get("page_hi"),
                     "start": w_any["start"] if w_any else None, "end": w_any["end"] if w_any else None,
                     "cls": cls, "similarity": round(sim, 3) if sim is not None else None, "A": side(a_w, a_f), "B": side(b_w, b_f)})
    n = sum(counts.values())
    main = st.result(tid)
    used = (main or {}).get("final", {}).get("used")
    return {"metrics": {"A": _metrics(db, tid, "A", wa, fa), "B": _metrics(db, tid, "B", wb, fb)}, "windows": rows,
            "agreement": {**counts, "total": n, "disagree_pct": round(100 * (counts["only_a"] + counts["only_b"]) / n) if n else 0,
                          "avg_similarity": round(sum(sims) / len(sims), 3) if sims else None},
            "used": used, "sampled": (main or {}).get("final", {}).get("sample")}


def use_side(db, tid: str, side: str) -> dict[str, Any]:
    """«Использовать ответ A/B как итог»: находки и итог выбранной модели становятся обычным результатом задачи сравнения."""
    st = ScanStore(db)
    src = f"{tid}:{side}"
    res = st.result(src)
    if res is None:
        raise KeyError(side)
    for table in ("scan_windows", "findings", "scan_docs"):
        db.execute(f"DELETE FROM {table} WHERE task_id=?", (tid,))
    st.clone(src, tid, set())
    main = st.result(tid) or {}
    final = {**res["final"], "used": side, "model": res["llm"], "sample": (main.get("final") or {}).get("sample")}
    st.save_result(tid, main.get("question", res["question"]), "compare", res["llm"], res["final_text"], final, {**res["stat"]})
    return {"used": side, "model": res["llm"], "findings": st.count_findings(tid)}


def export_markdown(db, tid: str, question: str) -> str:
    r = build_report(db, tid)
    m, ag = r["metrics"], r["agreement"]
    L = [f"# {question}", "", f"Сравнение моделей: **A** `{m['A']['model']}` и **B** `{m['B']['model']}`", ""]
    L += ["| Метрика | A | B |", "|---|---|---|"]
    rows = [("Окон", "windows"), ("Окон с находкой", "found"), ("Время на окна, с", "seconds"), ("Секунд на окно", "sec_per_window"),
            ("Токенов/с", "tokens_per_s"), ("Итог, с", "final_seconds"), ("Цитат проверено, %", "verified_pct"), ("Усечённых окон", "truncated"),
            ("Ошибок", "errors")]
    for title, k in rows:
        L.append(f"| {title} | {m['A'][k] if m['A'][k] is not None else '—'} | {m['B'][k] if m['B'][k] is not None else '—'} |")
    q = lambda s: f"{s['quotes']['ok']} ✔ {s['quotes']['near']} ◐ {s['quotes']['bad']} ✖"
    L.append(f"| Цитаты | {q(m['A'])} | {q(m['B'])} |")
    L += ["", f"Согласие по окнам: обе нашли — {ag['both']}, только A — {ag['only_a']}, только B — {ag['only_b']}, "
          f"ничего — {ag['none']}, ошибки — {ag['error']}; расхождений {ag['disagree_pct']} %"
          + (f"; сходство ответов в общих окнах {round(ag['avg_similarity'] * 100)} %" if ag["avg_similarity"] is not None else ""), ""]
    for side in ("A", "B"):
        L += [f"## Итог {side} ({m[side]['model']})", "", m[side]["final_text"] or "(нет итогового ответа)", ""]
    L += ["## Окна", ""]
    for w in r["windows"]:
        L.append(f"### [{w['doc']}{', ' + w['where'] if w['where'] else ''}] — {w['cls']}")
        for side in ("A", "B"):
            sd = w[side]
            if sd:
                L += ["", f"**{side}** ({sd['status']}, {sd['seconds'] and round(sd['seconds'], 1)} с):", sd["text"] or "—"]
        L.append("")
    return "\n".join(L)
