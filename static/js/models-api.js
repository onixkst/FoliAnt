// Загрузка данных об Ollama, моделях и видеокарте и общие действия (используются и страницей анализа документов).
import { state, setState, toast } from './store.js';
import { get, post, put, ApiError } from './api.js';

export async function loadModels(refresh = true) {
  const d = await get(`/models?refresh=${refresh}`);
  setState({ modelsData: d, ollama: d.ollama });
  return d;
}

export async function loadGpu(fresh = false) {
  try {
    const g = await get(`/gpu?fresh=${fresh}`);
    setState({ gpu: g });
    return g;
  } catch { return null; }
}

export async function loadSpec() {
  if (state.paramsSpec) return state.paramsSpec;
  const s = await get('/params/spec');
  setState({ paramsSpec: s });
  return s;
}

// Сохранение настройки с откатом при ошибке сервера
export async function saveSetting(key, value) {
  const before = state.settings[key];
  setState({ settings: { ...state.settings, [key]: value } });
  try {
    await put('/settings', { values: { [key]: value } });
    return true;
  } catch (e) {
    setState({ settings: { ...state.settings, [key]: before } });
    toast('error', 'toast.setting_failed', { reason: e instanceof ApiError ? e.message : String(e) });
    return false;
  }
}

let paramTimer = null;
// Параметры модели: мгновенно в интерфейсе, на сервер — с задержкой (пока пользователь печатает)
export function saveParams(next, delay = 450) {
  setState({ settings: { ...state.settings, 'model.params': next } });
  clearTimeout(paramTimer);
  paramTimer = setTimeout(async () => {
    try {
      await put('/settings', { values: { 'model.params': next } });
    } catch (e) {
      toast('error', 'toast.setting_failed', { reason: e.message });
      const s = await get('/settings');
      setState({ settings: s.values });
    }
  }, delay);
}

export async function startOllama() {
  try { const st = await post('/ollama/start'); setState({ ollama: st }); toast('success', 'models.toast.started'); }
  catch (e) { toast('error', 'models.toast.start_failed', { reason: e.detail?.message || e.message }); }
  return loadModels().catch(() => {});
}

export async function unloadModels(model) {
  try { await post('/models/unload', model ? { model } : {}); toast('success', 'models.toast.unloaded'); }
  catch (e) { toast('error', 'toast.command_failed', { reason: e.detail?.message || e.message }); }
  return loadModels(false).catch(() => {});
}

// Автоисправление из предупреждения (см. app/core/warnings.py)
export async function applyFix(fix) {
  if (!fix) return;
  if (fix.kind === 'set_param') {
    saveParams({ ...state.settings['model.params'], [fix.key]: fix.value }, 0);
  } else if (fix.kind === 'start_ollama') {
    await startOllama();
  } else if (fix.kind === 'unload_models') {
    await unloadModels(null);
  } else if (fix.kind === 'build_index') {
    window.dispatchEvent(new Event('foliant-build-index'));
  } else if (fix.kind === 'open_page') {
    location.hash = `#/${fix.page}`;
  }
}
