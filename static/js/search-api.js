// Данные и действия раздела «Поиск» (полный скан, RAG, гибрид, сравнение).
import { state, setState, toast, reportError } from './store.js';
import { get, post, put } from './api.js';

export async function loadSearchOptions() {
  const o = await get('/search/options');
  setState({ searchOpts: o });
  return o;
}

export async function loadScanResult(id) {
  const r = await get(`/search/${id}/result`);
  setState({ scan: { ...state.scan, [id]: r } });
  return r;
}

// «Цитата верна» (ложное ✖): пометка сохраняется на сервере и сразу применяется к находке в открытом результате.
export async function markQuoteOk(id, finding, ok) {
  const r = await post(`/search/findings/${finding.id}/quote-ok`, { ok });
  const cur = state.scan[id];
  if (cur) setState({ scan: { ...state.scan, [id]: { ...cur, findings: cur.findings.map((x) => (x.id === finding.id ? { ...x, user_ok: Boolean(r.finding.user_ok) } : x)) } } });
}

// Находка пришла по SSE во время работы: добавляем, если результат уже загружен (дубликаты по id отбрасываем)
export function appendFinding(id, item) {
  const cur = state.scan[id];
  if (item.run || !cur || cur.findings.some((f) => f.id === item.id)) return;   // находки прогонов A/B сравнения в обычный результат не попадают
  const { kind, ...f } = item;
  setState({ scan: { ...state.scan, [id]: { ...cur, findings: [...cur.findings, f] } } });
}

let optTimer = null;
// Параметры скана: мгновенно в интерфейсе, на сервер — с задержкой
export function saveScanOptions(next, delay = 450) {
  setState({ settings: { ...state.settings, 'scan.options': next } });
  clearTimeout(optTimer);
  optTimer = setTimeout(() => put('/settings', { values: { 'scan.options': next } })
    .catch((e) => toast('error', 'toast.setting_failed', { reason: e.detail?.message || e.message })), delay);
}

let ragTimer = null;
// Параметры индекса и RAG: мгновенно в интерфейсе, на сервер — с задержкой
export function saveRagOptions(next, delay = 450) {
  setState({ settings: { ...state.settings, 'rag.options': next } });
  clearTimeout(ragTimer);
  ragTimer = setTimeout(() => put('/settings', { values: { 'rag.options': next } })
    .catch((e) => toast('error', 'toast.setting_failed', { reason: e.detail?.message || e.message })), delay);
}

let cmpTimer = null;
export function saveCompareOptions(next, delay = 450) {
  setState({ settings: { ...state.settings, 'compare.options': next } });
  clearTimeout(cmpTimer);
  cmpTimer = setTimeout(() => put('/settings', { values: { 'compare.options': next } })
    .catch((e) => toast('error', 'toast.setting_failed', { reason: e.detail?.message || e.message })), delay);
}

export function saveTargets(targets) {
  setState({ settings: { ...state.settings, 'search.targets': targets } });
  put('/settings', { values: { 'search.targets': targets } }).catch(() => {});
}

export async function retryScan(id, kind, shrink) {
  try {
    const r = await post(`/search/${id}/retry`, { kind, shrink: shrink || 0.5 });
    location.hash = `#/task/${r.task.id}`;
    return r.task;
  } catch (e) { reportError(e); return null; }
}

export async function expandToFullScan(id) {
  try {
    const r = await post(`/search/${id}/expand`);
    location.hash = `#/task/${r.task.id}`;
  } catch (e) { reportError(e); }
}

// Ссылка вида [файл, стр. 5] или [файл, стр. 5-7] в тексте ответа
const PG = String.fromCharCode(0x441, 0x442, 0x440);   // слово страницы в ссылках [файл, стр. N]: формат данных, не текст интерфейса
export const REF_RE = new RegExp(`\\[([^\\[\\]\\n]{1,200}?),\\s*${PG}\\.\\s*(\\d+)(?:\\s*[-\u2013]\\s*(\\d+))?\\]`, 'g');

export function sourceOf(result, name) {
  if (!result) return null;
  return result.docs.find((d) => d.name === name) || result.docs.find((d) => name && (d.name.toLowerCase() === name.toLowerCase())) || null;
}

// Настройки, от которых зависит запуск анализа, одним объектом; `ready` — все JSON-настройки уже загружены.
export function searchSettings(settings) {
  const cfg = {
    targets: settings['search.targets'] || [], so: settings['scan.options'], rag: settings['rag.options'], params: settings['model.params'],
    mode: settings['search.mode'] || 'scan', llm: settings['models.llm'], llmFinal: settings['models.llm_final'], embed: settings['models.embed'],
    llmB: settings['models.llm_b'], cmpOpts: settings['compare.options'],
  };
  return { ...cfg, ready: Boolean(cfg.so && cfg.params && cfg.rag && cfg.cmpOpts) };
}
