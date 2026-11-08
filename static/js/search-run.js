// Состояние страницы «Анализ документов»: расчёт сводки, запуск, построение индекса, предпросмотр отбора.
import { useEffect, useState } from './lib.js';
import { useStore, toast, reportError } from './store.js';
import { t } from './i18n.js';
import { post } from './api.js';
import { searchSettings } from './search-api.js';

const PLAN_DELAY_MS = 600;
let planSeq = 0;        // номер последнего запроса сводки: ответы устаревших запросов отбрасываются

// `draft` — черновик вопроса, `cmpOn` — включено ли сравнение моделей.
export function useSearchRun(draft, cmpOn) {
  const settings = useStore((s) => s.settings);
  const ollamaState = useStore((s) => s.ollama?.state);
  const modelCount = useStore((s) => s.modelsData?.models?.length);
  const cfg = searchSettings(settings);
  const [plan, setPlan] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [starting, setStarting] = useState(false);
  const [preview, setPreview] = useState(null);
  const [previewBusy, setPreviewBusy] = useState(false);
  const [autoRun, setAutoRun] = useState(false);

  const body = () => ({ question: draft.question, targets: cfg.targets, mode: cfg.mode, llm: cfg.llm, llm_final: cfg.llmFinal, embed_model: cfg.embed,
    params: cfg.params, scan: cfg.so, rag: cfg.rag, ...(cmpOn ? { llm_b: cfg.llmB, compare: cfg.cmpOpts } : {}) });
  const planKey = JSON.stringify([draft.question.trim() === '', cfg.targets, cfg.mode, cfg.llm, cfg.llmFinal, cfg.embed, cfg.params, cfg.so, cfg.rag,
    cmpOn, cfg.llmB, cfg.cmpOpts, ollamaState, modelCount]);

  const loadPlan = async (seq) => {
    try {
      const p = await post('/search/plan', body());
      if (seq === planSeq) { setPlan(p); setError(null); }
    } catch (e) { if (seq === planSeq) { setError(e.detail?.message || e.message); setPlan(null); } }
    if (seq === planSeq) setBusy(false);
  };
  const goToTask = (r) => { location.hash = `#/task/${r.task.id}`; };

  const start = async () => {
    setStarting(true);
    try {
      goToTask(await post(cmpOn ? '/search/compare' : '/search/scan', body()));
    } catch (e) {
      const d = e.detail || {};
      if (d.warnings) setPlan((p) => ({ ...(p || {}), warnings: d.warnings, blocked: true }));
      reportError(e);
    }
    setStarting(false);
  };
  const buildIndex = async () => {
    try { goToTask(await post('/index/build', body())); } catch (e) { reportError(e); }
  };
  const clearIndex = async () => {
    if (!window.confirm(t('index.clear_confirm'))) return;
    try {
      await post('/index/clear', { targets: cfg.targets, glob: cfg.so.glob });
      toast('success', 'index.cleared');
      planSeq += 1;
      await loadPlan(planSeq);
    } catch (e) { reportError(e); }
  };
  const runPreview = async () => {
    setPreviewBusy(true);
    try { setPreview(await post('/search/preview', body())); } catch (e) { reportError(e); }
    setPreviewBusy(false);
  };
  const canStart = Boolean(plan) && !plan.blocked && !starting;

  useEffect(() => {                                     // сводка пересчитывается с задержкой
    if (!cfg.ready) return undefined;
    const seq = ++planSeq;
    setBusy(true);
    setPreview(null);
    const timer = setTimeout(() => loadPlan(seq), PLAN_DELAY_MS);
    return () => clearTimeout(timer);
  }, [planKey]);
  useEffect(() => {                                     // «Исправить» у предупреждения INDEX_STALE
    const h = () => buildIndex();
    window.addEventListener('foliant-build-index', h);
    return () => window.removeEventListener('foliant-build-index', h);
  });
  useEffect(() => {                                     // горячая клавиша «Искать» (назначается в настройках)
    const h = () => { if (canStart && draft.question.trim()) start(); };
    window.addEventListener('foliant-search-run', h);
    return () => window.removeEventListener('foliant-search-run', h);
  });
  useEffect(() => {                                     // «Запустить» из шаблона: настройки уже применены
    if (autoRun && !starting) { setAutoRun(false); if (draft.question.trim()) start(); }
  }, [autoRun]);

  return { cfg, plan, busy, error, starting, preview, previewBusy, canStart, start, buildIndex, clearIndex, runPreview,
    requestRun: () => setAutoRun(true) };
}
