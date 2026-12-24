"""Сравнение моделей и настроек: одни и те же окна читают стороны A, B (и при желании C, D) по очереди, с выгрузкой модели между прогонами.

Каждый прогон — обычный `ScanRun` со своим ключом результатов `<id>:A` / `<id>:B` / …; выборка окон выбирается один раз и сохраняется
в контрольной точке, поэтому продолжение после остановки читает те же окна и не повторяет готовые.
"""
from __future__ import annotations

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
from .compare_options import LABELS, CompareOptionError, DEFAULTS, SAMPLE_MODES, SPEC, duplicate_sides, sides as build_sides, spec, validate  # noqa: F401  (публичный интерфейс модуля)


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
        sides = build_sides(p["llm"], p["llm_b"], opt)
        if any(not x["llm"] for x in sides) or duplicate_sides(sides):
            raise RuntimeError("compare sides are not distinct")
        ctx.set_stages([("prepare", "stage.compare.prepare")] + [(f"model_{x['label'].lower()}", f"stage.compare.model_{x['label'].lower()}") for x in sides])
        runs = [ScanRun(ctx, ollama, db, docling, llm=x["llm"], label=x["label"], final=opt["final"], params_override=x["params"]) for x in sides]
        a = runs[0]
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
            ctx.set_total(len(runs) * len(sample), len(runs) * weight, unit="windows")
            for run in runs:
                run.sample_n = len(sample)
            ctx.log("info", f"compare: {' vs '.join(x['llm'] for x in sides)}; windows {len(sample)} of {len(keep)} sampled ({opt['sample_mode']})")
            for i, run in enumerate(runs):
                ctx.stage(f"model_{run.label.lower()}", model=run.llm)
                if i:
                    await run.prepare_adopting(a)
                t0 = time.monotonic()
                await run.scan_jobs(by_doc)
                await run.finish(files, time.monotonic() - t0)
                if opt["unload_between"] and i < len(runs) - 1:       # на 8 ГБ две модели вместе не помещаются
                    try:
                        await ollama.client.unload(run.llm)
                    except OllamaError:
                        pass
            store.save_result(ctx.task_id, p["question"], "compare", " | ".join(x["llm"] for x in sides), "",
                              {"mode": "compare", "a": sides[0]["llm"], "b": sides[1]["llm"], "sides": sides, "sample": len(sample), "candidates": len(keep)},
                              {"windows": len(sample), "llm_a": sides[0]["llm"], "llm_b": sides[1]["llm"]})
        except ScanError as exc:
            raise RuntimeError(str(exc)) from exc
        finally:
            for run in runs:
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


def _sides_of(db, tid: str) -> list[dict[str, Any]]:
    """Стороны сравнения по параметрам задачи (в порядке A, B, C, D)."""
    row = db.query_one("SELECT params_json FROM tasks WHERE id=?", (tid,))
    p = loads(row["params_json"], {}) if row else {}
    return build_sides(p.get("llm", ""), p.get("llm_b", ""), validate(p.get("compare")))


def _pairs(labels: list[str], wins: dict[str, dict], finds: dict[str, dict]) -> list[dict[str, Any]]:
    """«Турнирная таблица»: для каждой пары сторон — как часто они согласны (обе нашли / обе не нашли) и насколько похожи ответы."""
    out = []
    for i, x in enumerate(labels):
        for y in labels[i + 1:]:
            keys = [k for k in wins[x] if k in wins[y] and wins[x][k]["status"] != "error" and wins[y][k]["status"] != "error"]
            agree = sum(1 for k in keys if (k in finds[x]) == (k in finds[y]))
            sims = [_similarity(finds[x][k]["text"], finds[y][k]["text"]) for k in keys if k in finds[x] and k in finds[y]]
            out.append({"a": x, "b": y, "windows": len(keys), "agree_pct": round(100 * agree / len(keys)) if keys else None,
                        "avg_similarity": round(sum(sims) / len(sims), 3) if sims else None})
    return out


def build_report(db, tid: str) -> dict[str, Any]:
    """Сводка сравнения: метрики по сторонам, согласие по окнам, итоговые ответы, попарное согласие."""
    st = ScanStore(db)
    sides = _sides_of(db, tid)
    labels = [x["label"] for x in sides]
    data = {lb: _side_rows(db, f"{tid}:{lb}") for lb in labels}
    wins = {lb: data[lb][0] for lb in labels}
    finds = {lb: data[lb][1] for lb in labels}
    docs = {d["doc_idx"]: d for d in st.docs(f"{tid}:A")}
    two = len(labels) == 2
    classes = ("both", "only_a", "only_b", "none", "error") if two else ("all", "some", "none", "error")
    rows: list[dict[str, Any]] = []
    counts = {c: 0 for c in classes}
    sims: list[float] = []
    for key in sorted(set().union(*(set(w) for w in wins.values()))):
        have = {lb: wins[lb].get(key) for lb in labels}
        found = {lb: finds[lb].get(key) for lb in labels}
        err = any(w and w["status"] == "error" for w in have.values())
        if err:
            cls = "error"
        elif two:
            cls = "both" if found["A"] and found["B"] else "only_a" if found["A"] else "only_b" if found["B"] else "none"
        else:
            n_found = sum(1 for f in found.values() if f)
            cls = "all" if n_found == len(labels) else "none" if n_found == 0 else "some"
        if any(w is None for w in have.values()):
            cls = "pending"
        else:
            counts[cls] += 1
        texts = [f["text"] for f in found.values() if f]
        sim = None
        if len(texts) >= 2:
            sim = sum(_similarity(texts[0], t) for t in texts[1:]) / (len(texts) - 1)
            sims.append(sim)
        d = docs.get(key[0]) or {}
        base = next((f for f in found.values() if f), None)
        w_any = next((w for w in have.values() if w), None)

        def side(w, f):
            return None if w is None else {"status": w["status"], "seconds": w["seconds"], "eval_tokens": w["eval_tokens"],
                                           "prompt_tokens": w["prompt_tokens"], "truncated": bool(w["truncated"]), "error": w["error"],
                                           "text": f["text"] if f else "", "q_ok": f["q_ok"] if f else 0, "q_near": f["q_near"] if f else 0,
                                           "q_bad": f["q_bad"] if f else 0, "id": f["id"] if f else None}
        rows.append({"doc_idx": key[0], "idx": key[1], "doc": d.get("name", ""), "md_path": d.get("md_path", ""),
                     "where": (base or {}).get("where", ""), "page_lo": (base or {}).get("page_lo"), "page_hi": (base or {}).get("page_hi"),
                     "start": w_any["start"] if w_any else None, "end": w_any["end"] if w_any else None,
                     "cls": cls, "similarity": round(sim, 3) if sim is not None else None,
                     **{lb: side(have[lb], found[lb]) for lb in labels}})
    n = sum(counts.values())
    disagree = counts["only_a"] + counts["only_b"] if two else counts["some"]
    main = st.result(tid)
    used = (main or {}).get("final", {}).get("used")
    return {"labels": labels, "sides": sides, "classes": list(classes),
            "metrics": {lb: _metrics(db, tid, lb, wins[lb], finds[lb]) for lb in labels}, "windows": rows,
            "agreement": {**counts, "total": n, "disagree_pct": round(100 * disagree / n) if n else 0,
                          "avg_similarity": round(sum(sims) / len(sims), 3) if sims else None},
            "pairs": _pairs(labels, wins, finds),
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
    m, ag, labels = r["metrics"], r["agreement"], r["labels"]
    sides = " и ".join(f"**{lb}** `{m[lb]['model']}`" for lb in labels)
    L = [f"# {question}", "", f"Сравнение моделей: {sides}", ""]
    L += ["| Метрика | " + " | ".join(labels) + " |", "|---|" + "---|" * len(labels)]
    rows = [("Окон", "windows"), ("Окон с находкой", "found"), ("Время на окна, с", "seconds"), ("Секунд на окно", "sec_per_window"),
            ("Токенов/с", "tokens_per_s"), ("Итог, с", "final_seconds"), ("Цитат проверено, %", "verified_pct"), ("Усечённых окон", "truncated"),
            ("Ошибок", "errors")]
    for title, k in rows:
        L.append(f"| {title} | " + " | ".join(str(m[lb][k]) if m[lb][k] is not None else "—" for lb in labels) + " |")
    q = lambda s: f"{s['quotes']['ok']} ✔ {s['quotes']['near']} ◐ {s['quotes']['bad']} ✖"
    L.append("| Цитаты | " + " | ".join(q(m[lb]) for lb in labels) + " |")
    if len(labels) == 2:
        agree = (f"обе нашли — {ag['both']}, только A — {ag['only_a']}, только B — {ag['only_b']}, ничего — {ag['none']}, ошибки — {ag['error']}")
    else:
        agree = f"все нашли — {ag['all']}, часть — {ag['some']}, ничего — {ag['none']}, ошибки — {ag['error']}"
    L += ["", f"Согласие по окнам: {agree}; расхождений {ag['disagree_pct']} %"
          + (f"; сходство ответов в общих окнах {round(ag['avg_similarity'] * 100)} %" if ag["avg_similarity"] is not None else ""), ""]
    if len(labels) > 2:
        L += ["| Пара | Согласны, % | Сходство ответов, % |", "|---|---|---|"]
        L += [f"| {p['a']} — {p['b']} | {p['agree_pct'] if p['agree_pct'] is not None else '—'} | "
              f"{round(p['avg_similarity'] * 100) if p['avg_similarity'] is not None else '—'} |" for p in r["pairs"]] + [""]
    for side in labels:
        L += [f"## Итог {side} ({m[side]['model']})", "", m[side]["final_text"] or "(нет итогового ответа)", ""]
    L += ["## Окна", ""]
    for w in r["windows"]:
        L.append(f"### [{w['doc']}{', ' + w['where'] if w['where'] else ''}] — {w['cls']}")
        for side in labels:
            sd = w[side]
            if sd:
                L += ["", f"**{side}** ({sd['status']}, {sd['seconds'] and round(sd['seconds'], 1)} с):", sd["text"] or "—"]
        L.append("")
    return "\n".join(L)
