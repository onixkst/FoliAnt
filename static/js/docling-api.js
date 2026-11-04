// Данные и действия раздела «Docling».
import { state, setState, toast } from './store.js';
import { get, post, put } from './api.js';

export async function loadStatus() {
  const s = await get('/docling/status');
  setState({ docling: { ...(state.docling || {}), status: s } });
  return s;
}

export async function loadOptions() {
  const o = await get('/docling/options');
  setState({ docling: { ...(state.docling || {}), spec: o } });
  return o;
}

export async function loadDocs() {
  const d = await get('/docling/docs');
  setState({ docling: { ...(state.docling || {}), docs: d.docs } });
  return d.docs;
}

let timer = null;
// Настройки конвертации: сразу в интерфейсе, на сервер — с задержкой
export function saveOptions(next, delay = 450) {
  const cur = state.docling || {};
  setState({ docling: { ...cur, spec: { ...cur.spec, values: next } } });
  clearTimeout(timer);
  timer = setTimeout(async () => {
    try { await put('/settings', { values: { 'docling.options': next } }); }
    catch (e) { toast('error', 'toast.setting_failed', { reason: e.message }); loadOptions().catch(() => {}); }
  }, delay);
}

export async function savePath(key, value) {
  try {
    await put('/settings', { values: { [key]: value } });
    setState({ settings: { ...state.settings, [key]: value } });
    await loadStatus();
    return true;
  } catch (e) { toast('error', 'toast.setting_failed', { reason: e.message }); return false; }
}

export async function startConvert(items, options) {
  try {
    const r = await post('/docling/convert', { items, options });
    toast('success', 'docling.toast.started');
    return r.task;
  } catch (e) { toast('error', 'toast.command_failed', { reason: e.detail?.message || e.message }); return null; }
}
