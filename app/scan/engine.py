"""Задача `search.scan` — полный скан документов моделью Ollama.

Порядок: подготовка (файлы, окна, калибровка символ/токен) → просмотр окон (по одному или `parallel` сразу,
контрольная точка после каждого окна) → проверка цитат → итог (с иерархической свёрткой) → запись результата.
"""
from __future__ import annotations

import asyncio
import statistics
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..core.tasks import TaskContext, TaskInterrupted, TaskKind
from ..ollama import params as P
from ..ollama import rules
from ..ollama.client import ModelMissing, OllamaDown, OllamaError
from . import answers, citations, final as FIN, options as SO, prompts as PR, windows as W
from .store import ScanStore
from ..rag import options as RO

KIND = "search.scan"
TRUNC_MARGIN = 0.03                    # prompt_eval_count ближе к num_ctx, чем на 3 % → окно «возможно усечено»
TRUNC_FIT = 1.05                       # ожидаемый промпт (символы / откалиброванное символов-на-токен) явно больше контекста…
TRUNC_DROP = 0.8                       # …а Ollama насчитала меньше 80 % от ожидаемого: она выбросила часть текста
CPT_REPLAN = 0.10                      # пересчитывать нарезку, если отношение символ/токен ушло больше чем на 10 %
CPT_SAMPLES = 24
WINDOW_RETRIES = 1                     # повтор окна при ошибке сервера (кроме «Ollama недоступна»)
RETRY_PAUSE_S = 1.5
PROBE_ATTEMPTS = 3


def is_truncated(prompt_chars: int, prompt_tokens: int, num_ctx: int, cpt: float) -> bool:
    """Ollama режет слишком длинный промпт без ошибки. По данным реальной Ollama 0.40.11 `prompt_eval_count` при этом падает
    примерно до половины `num_ctx` (а не равен ему), поэтому признак двойной: счёт у самой границы контекста либо счёт заметно
    ниже ожидаемого для текста, который заведомо не помещается."""
    if prompt_tokens <= 0:
        return False
    if num_ctx * (1 - TRUNC_MARGIN) <= prompt_tokens <= num_ctx:
        return True
    expected = prompt_chars / max(cpt, 0.5)
    return expected > num_ctx * TRUNC_FIT and prompt_tokens < expected * TRUNC_DROP


class ScanError(Exception):
    """Невозможно выполнить запуск (нет файлов, нет модели): задача завершается как «ошибка»."""


def expand_targets(targets: list[str], glob: str = "*.md", recursive: bool = True) -> list[Path]:
    """Файлы для скана: файл — как есть; папка — по маске (рекурсивно по умолчанию), сортировка как в скрипте."""
    seen: set[str] = set()
    out: list[Path] = []
    for t in targets:
        p = Path(t)
        if p.is_dir():
            found = sorted(p.rglob(glob) if recursive else p.glob(glob))
            items = [f for f in found if f.is_file()]
        elif p.is_file():
            items = [p]
        else:
            items = []
        for f in items:
            key = str(f)
            if key not in seen:
                seen.add(key)
                out.append(f)
    return out


def read_text(path: Path) -> tuple[str, bool]:
    """Текст файла и признак «были недекодируемые байты»."""
    raw = path.read_bytes()
    try:
        return raw.decode("utf-8-sig"), False
    except UnicodeDecodeError:
        return raw.decode("utf-8", errors="replace"), True


def split_key(key: str) -> tuple[int, int, int]:
    a = key.split(":")
    return int(a[0]), int(a[1]), int(a[2]) if len(a) > 2 else 0


def join_key(doc_idx: int, idx: int, sub: int = 0) -> str:
    return f"{doc_idx}:{idx}:{sub}"


@dataclass
class DocPlan:
    idx: int
    path: Path
    name: str
    chars: int
    cpt: float
    win_chars: int
    windows: int
    total_weight: float = 0.0
    no_markers: bool = False
    bad_utf8: bool = False


async def gather_or_cancel(coros: list) -> list:
    """Как `asyncio.gather`, но при первой ошибке (или отмене) остальные запросы отменяются и дожидаются — фоновых хвостов не остаётся."""
    tasks = [asyncio.ensure_future(c) for c in coros]
    try:
        return await asyncio.gather(*tasks)
    except BaseException:
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        raise


def median_cpt(samples: list[float], default: float) -> float:
    return statistics.median(samples) if samples else default


class LabeledCtx:
    """Контекст одного из двух прогонов сравнения моделей: тот же движок задач, но ключ результатов `<id>:<метка>`, счётчики и
    контрольные точки — с меткой, предупреждения — с пометкой стороны, общий прогресс ведёт сравнение."""

    def __init__(self, ctx: TaskContext, label: str, key: str):
        self._ctx, self.label, self.task_id = ctx, label, key

    def __getattr__(self, name):
        return getattr(self._ctx, name)

    def counter(self, name: str, delta: float = 1, **kw) -> None:
        self._ctx.counter(f"{name}_{self.label}", delta, **kw)

    def warn(self, code: str, level: str = "warn", **params) -> None:
        self._ctx.warn(code, level, side=self.label, **params)

    def metrics(self, **kv) -> None:
        self._ctx.metrics(**{f"{k}_{self.label}": v for k, v in kv.items()})

    def save_checkpoint(self, key: str, value=True) -> None:
        self._ctx.save_checkpoint(f"{self.label}:{key}", value)

    def checkpoints(self, prefix: str = "") -> dict:
        n = len(self.label) + 1
        return {k[n:]: v for k, v in self._ctx.checkpoints(f"{self.label}:{prefix}").items()}

    def set_total(self, *a, **kw) -> None:        # общий прогресс (2 × окон выборки) выставляет сравнение
        pass

    def set_stages(self, *a, **kw) -> None:
        pass

    def item(self, item: dict) -> None:
        self._ctx.item({**item, "run": self.label})


class ScanRun:
    def __init__(self, ctx: TaskContext, ollama, db, docling=None, *, llm: str | None = None, label: str | None = None,
                 key: str | None = None, final: bool = True, params_override: dict[str, Any] | None = None):
        self.label = label
        self.ctx = LabeledCtx(ctx, label, key or f"{ctx.task_id}:{label}") if label else ctx
        self.ollama = ollama
        self.docling = docling
        self.store = ScanStore(db)
        p = ctx.params
        self.question: str = p["question"]
        self.llm: str = llm or p["llm"]
        self.llm_final: str = self.llm if label else (p.get("llm_final") or self.llm)
        self.so = SO.validate(p.get("scan"))
        if label:                                      # сравнение: все окна выборки, итог — по желанию
            self.so = {**self.so, "first": False, **({} if final else {"final_mode": "none"})}
        self.eval_tokens = 0
        self.eval_ns = 0
        self.prompt_tokens = 0
        self.final_seconds = 0.0
        self.sample_n: int | None = None
        self.params = P.validate_params({**(p.get("params") or {}), **(params_override or {})})
        self.num_ctx = int(self.params["num_ctx"])
        self.prompts = PR.merged(self.so["prompts"])
        self.none_words = answers.parse_none_words(self.so["none_words"])
        self.samples: list[float] = []
        self.cpt: float = float(p.get("cpt") or W.CHARS_PER_TOKEN_DEFAULT)
        self.plans: list[DocPlan] = []
        self.call_seconds: list[float] = []
        self.truncated = 0
        self.cut = 0
        self.empty = 0
        self.errors = 0
        self.processed = 0
        self.caps: list[str] | None = None
        self.sem = asyncio.Semaphore(self.so["parallel"])
        self.mode: str = p.get("mode") or "scan"
        self.hybrid = self.mode == "hybrid"
        self.embed_model: str = p.get("embed_model") or ""
        self.rag = RO.validate(p.get("rag"))
        self.hyb: dict[str, Any] = {}

    # --- запрос к модели ---------------------------------------------------------
    def _request(self, model: str, extra_predict: int | None = None) -> dict[str, Any]:
        info = self.ollama.catalog.get(model)
        caps = info.capabilities if info is not None else None
        params = dict(self.params)
        if extra_predict is not None:
            params["num_predict"] = extra_predict
        return P.build_request(params, capabilities=caps)

    async def _chat(self, model: str, messages: list[dict[str, str]], *, stream: bool, predict: int | None = None):
        req = self._request(model, predict)
        on_token = (lambda d: self.ctx.stream(d)) if stream else None
        try:
            return await self.ollama.client.chat(model, messages, options=req["options"], think=req.get("think"),
                                                 keep_alive=req.get("keep_alive"), stream=stream, on_token=on_token)
        except OllamaDown as exc:
            raise TaskInterrupted("ollama_down", str(exc)) from exc

    # --- подготовка --------------------------------------------------------------
    async def prepare(self) -> list[Path]:
        ctx, so = self.ctx, self.so
        ctx.stage("prepare")
        if self.docling is not None and await self.docling.release_if_idle():
            ctx.log("info", "Docling worker closed: its RAM/VRAM is freed for the model")
        try:
            await self.ollama.models(refresh=True)
        except OllamaDown as exc:
            raise TaskInterrupted("ollama_down", str(exc)) from exc
        for name in {self.llm, self.llm_final} | ({self.embed_model} if self.hybrid else set()):
            if self.ollama.catalog.get(name) is None:
                raise ScanError(f"model not found: {name}")
        files = await asyncio.to_thread(expand_targets, ctx.params.get("targets") or [], so["glob"], so["recursive"])
        if not files:
            raise ScanError("no files match the targets and mask")
        # откалиброванное ранее значение (при продолжении) и калибровка по пробному запросу
        saved = ctx.checkpoints("calib").get("calib")
        if saved:
            self.cpt = float(saved["cpt"])
            self.samples = list(saved.get("samples", []))
        else:
            await self.calibrate(files)           # нужна и для окон в токенах, и как опорный счёт для обнаружения усечения
        if self.hybrid:
            files = await self.build_hybrid_plans(files)
        else:
            await self.build_plans(files)
        return files

    async def calibrate(self, files: list[Path]) -> None:
        """Пробный запрос с началом самого длинного документа: фактический `prompt_eval_count` → символов на токен."""
        ctx = self.ctx
        biggest = max(files, key=lambda f: f.stat().st_size)
        text, _ = await asyncio.to_thread(read_text, biggest)
        want = min(W.window_chars(self.so["window_size"], self.so["window_unit"], self.cpt), int(self.num_ctx * 0.8))
        chunk = text[:want]                       # заведомо помещается в контекст: счёт токенов честный
        for _ in range(PROBE_ATTEMPTS):
            msgs = PR.build_window(self.prompts, question=self.question, doc=biggest.stem, n=1, total=1, text=chunk,
                                   lang_mode=self.so["answer_lang"], lang_custom=self.so["answer_lang_custom"],
                                   no_think=self.so["no_think"])
            try:
                res = await self._chat(self.llm, msgs, stream=False, predict=1)
            except ModelMissing as exc:
                raise ScanError(str(exc)) from exc
            except OllamaError as exc:                 # проба необязательна: без неё берём значение по умолчанию
                ctx.log("warn", f"calibration probe failed ({exc}); using the default chars/token")
                return
            n = res.stats.prompt_eval_count
            if n <= 0:
                ctx.log("warn", "calibration: server returned no prompt_eval_count, keeping the default chars/token")
                return
            chars = sum(len(m["content"]) for m in msgs)
            if is_truncated(chars, n, self.num_ctx, self.cpt):    # проба сама усечена — берём текст короче
                chunk = chunk[: len(chunk) // 2]
                continue
            self.samples = [chars / n]
            self.cpt = chars / n
            ctx.save_checkpoint("calib", {"cpt": self.cpt, "samples": self.samples})
            ctx.log("info", f"calibration: {chars} chars = {n} tokens → {self.cpt:.2f} chars/token")
            return
        ctx.log("warn", "calibration failed: probe prompt does not fit the context; using the default chars/token")

    def _plan_doc(self, idx: int, path: Path, text: str, cpt: float, win_chars: int | None = None) -> DocPlan:
        so = self.so
        if win_chars is None:
            win_chars = W.window_chars(so["window_size"], so["window_unit"], cpt)
        ov = int(so["overlap"] * cpt) if so["window_unit"] == "tokens" else int(so["overlap"])
        ov = max(0, min(ov, win_chars - 1))
        wins = list(W.windows(text, win_chars, ov))
        return DocPlan(idx, path, path.stem, len(text), cpt, win_chars, len(wins), float(sum(e - s for s, e in wins)),
                       not W.PAGE_RE.search(text))

    def _overlap_chars(self, plan: DocPlan) -> int:
        so = self.so
        ov = int(so["overlap"] * plan.cpt) if so["window_unit"] == "tokens" else int(so["overlap"])
        return max(0, min(ov, plan.win_chars - 1))

    async def build_plans(self, files: list[Path]) -> None:
        ctx = self.ctx
        saved = {d["doc_idx"]: d for d in self.store.docs(ctx.task_id)}
        plans: list[DocPlan] = []
        changed: list[str] = []
        for i, f in enumerate(files):
            await ctx.checkpoint()
            text, bad = await asyncio.to_thread(read_text, f)
            row = saved.get(i)
            if row and row["md_path"] == str(f) and row["chars"] == len(text):
                plan = self._plan_doc(i, f, text, float(row["cpt"]), int(row["win_chars"]))
            else:
                if row:
                    changed.append(f.name)
                    self.store.reset_doc(ctx.task_id, i)
                plan = self._plan_doc(i, f, text, self.cpt)
                self.store.save_doc(ctx.task_id, i, str(f), f.stem, plan.chars, plan.cpt, plan.win_chars, plan.windows)
            plan.bad_utf8 = bad
            plans.append(plan)
        self.plans = plans
        if changed:
            ctx.warn("SCAN_FILE_CHANGED", n=len(changed), names=", ".join(changed[:5]))
        self._set_total()
        bad = [p.name for p in plans if p.bad_utf8]
        if bad:
            ctx.warn("SCAN_BAD_UTF8", n=len(bad), names=", ".join(bad[:5]))
        nomark = [p.name for p in plans if p.no_markers]
        if nomark:
            ctx.warn("NO_PAGE_MARKERS", n=len(nomark), names=", ".join(nomark[:5]))
        self._check_budget()

    async def build_hybrid_plans(self, files: list[Path]) -> list[Path]:
        """Гибрид: окна выбирает индекс (эмбеддинги + ключевой поиск); отобранные интервалы сохраняются как «ожидающие» окна —
        продолжение и повторы читают их из БД, а не пересчитывают отбор."""
        from ..rag.hybrid import select_spans
        from ..rag.store import IndexStore
        ctx = self.ctx
        saved = self.store.docs(ctx.task_id)
        cp = ctx.checkpoints("hybrid").get("hybrid")
        if saved:
            self.hyb = cp or {}
            plans = []
            for d in saved:
                wins = [w for w in self.store.windows(ctx.task_id, d["doc_idx"]) if w["sub"] == 0]
                plans.append(DocPlan(d["doc_idx"], Path(d["md_path"]), d["name"], d["chars"], float(d["cpt"]), d["win_chars"], d["windows"],
                                     float(sum(w["end"] - w["start"] for w in wins))))
            self.plans = plans
            self._set_total()
            return [p.path for p in plans]
        idx_store = IndexStore(self.store.db)
        paths = [str(f) for f in files]
        ready = [m for m in paths if (r := idx_store.doc(m)) and r["emb_model"] == self.embed_model and not idx_store.null_embeddings(r["id"])]
        if len(ready) < len(paths):
            ctx.warn("INDEX_STALE", missing=len(paths) - len(ready), stale=0, level="warn" if ready else "error")
        if not ready:
            raise ScanError("index is not built for the selected documents")
        win = W.window_chars(self.so["window_size"], self.so["window_unit"], self.cpt)
        ov = int(self.so["overlap"] * self.cpt) if self.so["window_unit"] == "tokens" else int(self.so["overlap"])
        ov = max(0, min(ov, win - 1))
        try:
            sel = await select_spans(self.ollama, idx_store, question=self.question, md_paths=ready, embed_model=self.embed_model,
                                     rag=self.rag, win_chars=win, overlap_chars=ov, llm=self.llm, params=self.params)
        except OllamaDown as exc:
            raise TaskInterrupted("ollama_down", str(exc)) from exc
        except OllamaError as exc:
            raise ScanError(f"embedding failed: {exc}") from exc
        plans = []
        for md in ready:
            spans = sel.spans.get(md)
            if not spans:
                continue
            i = len(plans)
            row = idx_store.doc(md)
            path = Path(md)
            self.store.save_doc(ctx.task_id, i, md, path.stem, int(row["chars"]), self.cpt, win, len(spans))
            for k, (a, b, _sc) in enumerate(spans):
                self.store.save_window(ctx.task_id, i, k, 0, a, b, "pending")
            plans.append(DocPlan(i, path, path.stem, int(row["chars"]), self.cpt, win, len(spans), float(sum(b - a for a, b, _ in spans))))
        self.plans = plans
        self.hyb = {"selected": sel.selected, "possible": sel.possible, "capped": sel.capped, "retrieved": len(sel.hits)}
        ctx.save_checkpoint("hybrid", self.hyb)
        ctx.log("info", f"hybrid: selected {sel.selected} of ≈{sel.possible} windows (savings ≈ {sel.savings_pct}%) from {len(sel.hits)} chunks")
        if sel.capped:
            ctx.warn("HYBRID_CAPPED", capped=sel.capped, limit=self.rag["max_windows"])
        if sel.possible and sel.selected > 0.6 * sel.possible:
            ctx.warn("HYBRID_NO_SAVINGS", selected=sel.selected, possible=sel.possible)
        if not plans:
            ctx.warn("HYBRID_EMPTY")
        self._set_total()
        return [p.path for p in plans]

    def _set_total(self) -> None:
        total = sum(p.windows for p in self.plans)
        weight = sum(p.total_weight for p in self.plans)
        self.ctx.set_total(total, weight, unit="windows")

    def _check_budget(self) -> None:
        so = self.so
        win = {"size": so["window_size"], "unit": so["window_unit"], "overlap": so["overlap"]}
        b = rules.window_budget(win, self.num_ctx, int(self.params.get("num_predict") or 0), self.cpt)
        if b["over"] > 0:
            level = "error" if b["window_tokens"] + rules.PROMPT_OVERHEAD_TOKENS >= self.num_ctx else "warn"
            self.ctx.warn("WINDOW_GT_CTX", level=level, **b)

    # --- основной цикл -------------------------------------------------------------
    async def run(self) -> None:
        ctx = self.ctx
        ctx.set_stages([("prepare", "stage.scan.prepare"), ("scan", "stage.scan.scan"), ("final", "stage.scan.final")])
        retry = ctx.params.get("retry") or {}
        only_keys = ctx.params.get("only_keys")
        parent = ctx.parent_id
        redo: set[tuple[int, int, int]] | None = None       # None — обычный запуск; иначе повтор отдельных окон
        shrink = 0.0
        spans: dict[tuple[int, int, int], tuple[int, int]] = {}
        if parent and (retry or only_keys is not None):
            kind = retry.get("kind") or "errors"
            keys = list(retry.get("keys") or only_keys or [])
            redo = {split_key(k) for k in keys if k != "final"}
            spans = {(w["doc_idx"], w["idx"], w["sub"]): (w["start"], w["end"]) for w in self.store.windows(parent)}
            shrink = float(retry.get("shrink") or 0) if kind == "truncated" else 0.0
            if not ctx.resume:
                self.store.clone(parent, ctx.task_id, redo, split=bool(shrink))
                ctx.log("info", f"retry from {parent}: kind={kind}, windows={len(redo)}, keys={keys[:20]}")
        files = await self.prepare()
        jobs_by_doc: dict[int, list[tuple[int, int, int, int]]] | None = None
        if redo is not None:
            jobs_by_doc = await self.retry_jobs(redo, shrink, spans)
            self.ctx.set_total(sum(len(v) for v in jobs_by_doc.values()), sum(e - s for v in jobs_by_doc.values() for _, _, s, e in v),
                               unit="windows")
        ctx.stage("scan")
        scan_started = time.monotonic()
        for plan in list(self.plans):
            await self.scan_doc(plan, None if jobs_by_doc is None else jobs_by_doc.get(plan.idx, []))
        await self.finish(files, time.monotonic() - scan_started)

    async def retry_jobs(self, redo: set[tuple[int, int, int]], shrink: float,
                         spans: dict[tuple[int, int, int], tuple[int, int]]) -> dict[int, list[tuple[int, int, int, int]]]:
        """Окна для повтора: те же границы (ошибки) либо подокна меньшего размера (усечённые). Границы берутся из записей родителя."""
        out: dict[int, list[tuple[int, int, int, int]]] = {}
        for di in sorted({k[0] for k in redo}):
            plan = self.plans[di]
            text = None
            ov = self._overlap_chars(plan)
            for (d, idx, sub) in sorted(k for k in redo if k[0] == di):
                if (d, idx, sub) not in spans:
                    continue
                s, e = spans[(d, idx, sub)]
                if shrink and sub == 0:
                    if text is None:
                        text, _ = await asyncio.to_thread(read_text, plan.path)
                    sw = max(200, int((e - s) * shrink))
                    for k, (s2, e2) in enumerate(W.windows(text[s:e], sw, min(ov, sw - 1)), 1):
                        out.setdefault(di, []).append((idx, k, s + s2, s + e2))
                else:
                    out.setdefault(di, []).append((idx, sub, s, e))
        return out

    def jobs_for(self, plan: DocPlan, text: str) -> list[tuple[int, int, int, int]]:
        """Все окна документа: (номер, подокно, начало, конец). Для гибрида — отобранные интервалы из БД."""
        if self.hybrid:
            rows = [w for w in self.store.windows(self.ctx.task_id, plan.idx) if w["sub"] == 0]
            return [(w["idx"], 0, w["start"], w["end"]) for w in rows]
        base = list(W.windows(text, plan.win_chars, self._overlap_chars(plan)))
        return [(i, 0, s, e) for i, (s, e) in enumerate(base)]

    async def all_jobs(self) -> dict[int, list[tuple[int, int, int, int]]]:
        """Окна всех документов плана (для выбора выборки при сравнении моделей)."""
        out: dict[int, list[tuple[int, int, int, int]]] = {}
        for plan in self.plans:
            text, _ = await asyncio.to_thread(read_text, plan.path)
            out[plan.idx] = self.jobs_for(plan, text)
        return out

    async def prepare_adopting(self, other: "ScanRun") -> None:
        """Вторая модель сравнения читает ровно те же окна: план берётся у первой; своя только калибровка символ/токен."""
        ctx = self.ctx
        try:
            await self.ollama.models(refresh=True)
        except OllamaDown as exc:
            raise TaskInterrupted("ollama_down", str(exc)) from exc
        if self.ollama.catalog.get(self.llm) is None:
            raise ScanError(f"model not found: {self.llm}")
        saved = ctx.checkpoints("calib").get("calib")
        if saved:
            self.cpt, self.samples = float(saved["cpt"]), list(saved.get("samples", []))
        else:
            files = [p.path for p in other.plans]
            if files:
                await self.calibrate(files)
        self.plans = list(other.plans)
        self.hyb = other.hyb
        for pl in self.plans:
            self.store.save_doc(ctx.task_id, pl.idx, str(pl.path), pl.name, pl.chars, pl.cpt, pl.win_chars, pl.windows)

    async def scan_jobs(self, by_doc: dict[int, list[tuple[int, int, int, int]]]) -> None:
        for plan in list(self.plans):
            jobs = by_doc.get(plan.idx)
            if jobs:
                await self.scan_doc(plan, jobs)

    async def scan_doc(self, plan: DocPlan, retry_jobs: list[tuple[int, int, int, int]] | None) -> None:
        ctx, so = self.ctx, self.so
        if retry_jobs is not None and not retry_jobs:
            return
        text, _ = await asyncio.to_thread(read_text, plan.path)
        pager = W.make_pager(text)
        bounds = W.page_bounds(text)
        done = self.store.done_windows(ctx.task_id, plan.idx)
        if retry_jobs is None and not self.hybrid and so["window_unit"] == "tokens" and not done and abs(self.cpt - plan.cpt) / plan.cpt > CPT_REPLAN:
            plan2 = self._plan_doc(plan.idx, plan.path, text, self.cpt)
            self.store.save_doc(ctx.task_id, plan.idx, str(plan.path), plan.name, plan2.chars, plan2.cpt, plan2.win_chars, plan2.windows)
            plan2.bad_utf8 = plan.bad_utf8
            self.plans[plan.idx] = plan2
            plan = plan2
            self._set_total()
        jobs = self.jobs_for(plan, text) if retry_jobs is None else retry_jobs
        found_first = so["first"] and retry_jobs is None and self.store.has_findings(ctx.task_id, plan.idx)   # находка уже была до остановки
        pending: list[tuple[int, int, int, int]] = []
        for job in jobs:
            idx, sub, s, e = job
            if (idx, sub) in done:
                ctx.skip(1, e - s)
            else:
                pending.append(job)
        total_w = plan.windows
        step = so["parallel"]
        i = 0
        while i < len(pending):
            await ctx.checkpoint()
            if found_first:
                for idx, sub, s, e in pending[i:]:
                    self.store.save_window(ctx.task_id, plan.idx, idx, sub, s, e, "skipped")
                    ctx.skip(1, e - s)
                break
            chunk = pending[i:i + step]
            i += step
            ctx.set_current(f"{plan.name}\n{chunk[0][0] + 1}/{total_w}")
            ctx.stage("scan", name=plan.name, n=chunk[0][0] + 1, total=total_w)
            ctx.stream_reset()
            results = await gather_or_cancel([self.do_window(plan, text, pager, bounds, j, total_w) for j in chunk])
            if so["first"] and "found" in results:
                found_first = True

    async def do_window(self, plan: DocPlan, text: str, pager, bounds, job: tuple[int, int, int, int], total_w: int) -> str:
        ctx, so = self.ctx, self.so
        idx, sub, s, e = job
        piece = text[s:e]
        msgs = PR.build_window(self.prompts, question=self.question, doc=plan.name, n=idx + 1, total=total_w, text=piece,
                               lang_mode=so["answer_lang"], lang_custom=so["answer_lang_custom"], no_think=so["no_think"])
        label = f"{plan.name} · {idx + 1}/{total_w}" + (f".{sub}" if sub else "")
        key = join_key(plan.idx, idx, sub)
        res = None
        last_exc: Exception | None = None
        async with self.sem:
            for attempt in range(WINDOW_RETRIES + 1):
                t0 = time.monotonic()
                try:
                    res = await self._chat(self.llm, msgs, stream=so["parallel"] == 1)
                    seconds = time.monotonic() - t0
                    break
                except ModelMissing as exc:
                    raise ScanError(str(exc)) from exc
                except TaskInterrupted:
                    raise
                except OllamaError as exc:
                    last_exc = exc
                    ctx.log("warn", f"{label}: {exc} (attempt {attempt + 1})")
                    await asyncio.sleep(RETRY_PAUSE_S)
        if res is None:
            self.errors += 1
            msg = str(last_exc)
            self.store.save_window(ctx.task_id, plan.idx, idx, sub, s, e, "error", error=msg[:500])
            ctx.error_item(key, label, msg)
            ctx.advance(1, e - s, label=label)
            return "error"
        st = res.stats
        prompt_chars = sum(len(m["content"]) for m in msgs)
        trunc = is_truncated(prompt_chars, st.prompt_eval_count, self.num_ctx, self.cpt)
        if trunc:
            self.truncated += 1
            ctx.log("warn", f"{label}: prompt_eval_count={st.prompt_eval_count} при num_ctx={self.num_ctx} и ≈{prompt_chars / self.cpt:.0f} ожидаемых токенах — окно усечено")
            ctx.counter("truncated")
        elif st.prompt_eval_count > 0:
            self.samples = (self.samples + [prompt_chars / st.prompt_eval_count])[-CPT_SAMPLES:]
            if so["window_unit"] == "tokens":
                self.cpt = median_cpt(self.samples, self.cpt)
                ctx.save_checkpoint("calib", {"cpt": self.cpt, "samples": self.samples})
        if res.done_reason == "length":
            self.cut += 1
        self.call_seconds.append(seconds)
        self.processed += 1
        self.eval_tokens += st.eval_count
        self.eval_ns += st.eval_duration
        self.prompt_tokens += st.prompt_eval_count
        m: dict[str, Any] = {"prompt_tokens": st.prompt_eval_count}
        if st.tokens_per_s:
            m["tokens_per_s"] = round(st.tokens_per_s, 1)
        ctx.metrics(**m)
        kind = answers.classify(res.content, self.none_words)
        finding = None
        status = "ok" if kind == "found" else kind
        if kind == "empty":
            self.empty += 1
            ctx.log("warn", f"{label}: пустой ответ модели" + (" (размышления заняли весь num_predict?)" if res.thinking else ""))
        if kind == "found":
            where = pager(s, e)
            lo, hi = bounds(s, e)
            quotes: list[dict] = []
            if so["citations"]:
                quotes = await asyncio.to_thread(citations.check_answer, res.content, piece, so["citations_threshold"])
            cs = citations.summarize(quotes)
            finding = {"doc": plan.name, "md_path": str(plan.path), "page_lo": lo, "page_hi": hi, "where": where,
                       "text": res.content, "quotes": quotes, "q_ok": cs["ok"], "q_near": cs["near"], "q_bad": cs["bad"],
                       "model": self.llm}
            ctx.counter("found")
            for k, name in (("ok", "quotes_ok"), ("near", "quotes_near"), ("bad", "quotes_bad")):
                if cs[k]:
                    ctx.counter(name, cs[k])
        fid = self.store.save_window(ctx.task_id, plan.idx, idx, sub, s, e, status, prompt_tokens=st.prompt_eval_count,
                                     eval_tokens=st.eval_count, seconds=seconds, truncated=trunc, finding=finding)
        if finding is not None:
            ctx.item({"kind": "finding", "id": fid, "doc_idx": plan.idx, "idx": idx, "sub": sub, **finding})
        ctx.advance(1, e - s, label=label)
        return "found" if kind == "found" else status

    async def unload_models(self) -> None:
        """После поиска выгружаем модели из памяти (если не отключено): Ollama иначе держит их до `keep_alive`.
        Ошибки не важны: Ollama могла быть уже остановлена. Приложение закрывается — выгружать некогда (и незачем: его остановит Job)."""
        if not self.so["unload_after"] or self.ctx._rt.shutting_down:
            return
        for name in {self.llm, self.llm_final} | ({self.embed_model} if self.hybrid and self.embed_model else set()):
            try:
                await asyncio.shield(self.ollama.client.unload(name))
            except (OllamaError, asyncio.CancelledError, OSError):
                pass

    # --- итог ------------------------------------------------------------------------
    async def finish(self, files: list[Path], scan_seconds: float) -> None:
        ctx, so = self.ctx, self.so
        findings = self.store.findings(ctx.task_id)
        n_win = self.sample_n if self.sample_n is not None else sum(p.windows for p in self.plans)
        stat = {"windows": n_win, "eval_tokens": self.eval_tokens, "prompt_tokens": self.prompt_tokens,
                "tokens_per_s": round(self.eval_tokens / (self.eval_ns / 1e9), 2) if self.eval_ns else None, "processed": self.processed, "files": len(files), "truncated": self.truncated,
                "errors": self.errors, "empty": self.empty, "cut": self.cut, "findings": len(findings),
                "parallel": so["parallel"], "num_ctx": self.num_ctx, "cpt": round(self.cpt, 3), "scan_seconds": round(scan_seconds, 2),
                "sec_per_window": round(sum(self.call_seconds) / len(self.call_seconds), 3) if self.call_seconds else None}
        if self.hybrid:
            stat["hybrid"] = self.hyb
        if self.truncated:
            ctx.warn("PROMPT_TRUNCATED", count=self.truncated, num_ctx=self.num_ctx)
        if self.cut:
            ctx.warn("ANSWER_CUT", n=self.cut, num_predict=self.params.get("num_predict"))
        if self.empty:
            ctx.warn("EMPTY_ANSWERS", n=self.empty)
        bad = sum(f["q_bad"] for f in findings)
        near = sum(f["q_near"] for f in findings)
        ok = sum(f["q_ok"] for f in findings)
        stat.update(q_ok=ok, q_near=near, q_bad=bad)
        if bad:
            ctx.warn("CITATIONS_UNVERIFIED", n=bad, ok=ok, near=near)
        final_info: dict[str, Any] = {"mode": so["final_mode"], "calls": 0, "levels": 0, "two_stage": False, "per_doc": {}}
        text = ""
        if findings and so["final_mode"] != "none":
            t_final = time.monotonic()
            text = await self.final_step(findings, final_info)
            self.final_seconds = time.monotonic() - t_final
            stat["final_seconds"] = round(self.final_seconds, 2)
        elif not findings:
            ctx.log("info", "nothing found")
        self.store.save_result(ctx.task_id, self.question, ctx.params.get("mode", "scan"), self.llm, text, final_info, stat)
        ctx.metrics(findings=len(findings))

    async def final_step(self, findings: list[dict[str, Any]], info: dict[str, Any]) -> str:
        ctx, so = self.ctx, self.so
        ctx.stage("final")
        ctx.stream_reset()
        by_doc: dict[str, list[str]] = {}
        for f in findings:
            by_doc.setdefault(f["doc"], []).append(FIN.format_finding(f["doc"], f["where"], f["text"]))
        overhead = len(self.question) + sum(len(self.prompts[k]) for k in ("final_system", "final_user", "fold_user"))
        budget = FIN.final_budget_chars(self.num_ctx, so["final_num_predict"], overhead, self.cpt)
        if self.llm_final != self.llm:
            try:
                await self.ollama.client.unload(self.llm)
            except OllamaError:
                pass

        async def ask(kind: str, doc: str, joined: str) -> str:
            await ctx.checkpoint()
            key = "final_user" if kind == "final" else "fold_user"
            msgs = PR.build_final(self.prompts, key=key, question=self.question, joined=joined, doc=doc,
                                  lang_mode=so["answer_lang"], lang_custom=so["answer_lang_custom"], no_think=so["no_think"])
            ctx.set_current(f"{'final' if kind == 'final' else 'fold'}: {doc or '—'}")
            last: Exception | None = None
            for attempt in range(2):
                try:
                    res = await self._chat(self.llm_final, msgs, stream=True, predict=so["final_num_predict"])
                    return res.content
                except ModelMissing as exc:
                    raise ScanError(str(exc)) from exc
                except TaskInterrupted:
                    raise
                except OllamaError as exc:
                    last = exc
                    await asyncio.sleep(RETRY_PAUSE_S)
            raise ScanError(f"final step failed: {last}")

        try:
            res = await FIN.build(by_doc, budget, ask, mode=so["final_mode"])
        except ScanError as exc:
            ctx.error_item("final", "final", str(exc))
            info["error"] = str(exc)
            return ""
        info.update(calls=res.calls, levels=res.levels, two_stage=res.two_stage, per_doc=res.per_doc,
                    clipped=res.clipped, budget_chars=budget)
        if res.two_stage:
            ctx.warn("FINAL_TWO_STAGE", calls=res.calls, levels=res.levels)
        if res.clipped:
            ctx.warn("FINDINGS_CLIPPED", n=res.clipped)
        return res.text


def scan_kind(ollama, db, docling=None) -> TaskKind:
    async def runner(ctx: TaskContext) -> None:
        run = ScanRun(ctx, ollama, db, docling)
        try:
            await run.run()
        except ScanError as exc:
            raise RuntimeError(str(exc)) from exc
        finally:
            await run.unload_models()

    def full_restart(params: dict) -> dict:           # «Повторить» — полный новый скан; повтор отдельных окон делается отдельными действиями
        return {k: v for k, v in params.items() if k not in ("retry", "only_keys")}

    return TaskKind(KIND, runner, "@task.search_scan", heavy=True, resumable=True, supports_retry_failed=True, retry_params=full_restart)
