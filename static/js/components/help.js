import { html, useEffect } from '../lib.js';
import { useStore, setState, state } from '../store.js';
import { t, helpEntry } from '../i18n.js';
import { Icon } from '../icons.js';
import { pushCloser } from '../hotkeys.js';
import { loadGpu } from '../models-api.js';

// Закрыватель по Esc регистрируется сразу при открытии, а не после отрисовки: Esc, нажатый тотчас после появления панели, должен её закрыть.
let unregisterCloser = null;

export function openHelp(id) {
  if (!unregisterCloser) unregisterCloser = pushCloser(closeHelp);
  setState({ help: id });
}

export function closeHelp() {
  if (unregisterCloser) { unregisterCloser(); unregisterCloser = null; }
  setState({ help: null });
}

const SECTIONS = ['what', 'more', 'less', 'recommend', 'when'];

// Рекомендация под обнаруженную видеокарту: до 10 ГБ — вариант для 8 ГБ, иначе для 12 ГБ и больше
function gpuAdvice(entry, gpu) {
  const g = gpu && gpu.gpus && gpu.gpus[Math.min(gpu.index || 0, gpu.gpus.length - 1)];
  const gb = g ? g.total_mb / 1024 : (gpu && gpu.manual_vram_gb) || null;
  if (!gb) return { line: t('help.gpu_unknown'), text: null };
  const text = gb <= 10 ? entry.recommend_8gb : entry.recommend_12gb;
  return { line: t('help.gpu_detected', { name: g ? g.name : t('models.gpu.manual'), gb: gb.toFixed(0) }), text };
}

export function HelpPanel() {
  const id = useStore((s) => s.help);
  const gpu = useStore((s) => s.gpu);
  useStore((s) => s.rev);
  useEffect(() => {
    if (!id) return undefined;
    if (!state.gpu) loadGpu();
    return undefined;
  }, [id]);
  if (!id) return null;
  const entry = helpEntry(id);
  const advice = entry && (entry.recommend_8gb || entry.recommend_12gb) ? gpuAdvice(entry, gpu) : null;
  return html`<aside class="help-panel" role="complementary" aria-label=${t('help.title')}>
    <div class="help-head"><h2>${entry ? entry.title : id}</h2>
      <button type="button" class="icon-btn" autofocus aria-label=${t('common.close')}
              onClick=${closeHelp}><${Icon} name="x" /></button></div>
    ${entry ? SECTIONS.filter((k) => entry[k] && entry[k] !== '—').map((k) => html`
      <section><h3>${t(`help.section.${k}`)}</h3><p>${entry[k]}</p>
        ${k === 'recommend' && advice ? html`<p class="gpu-advice"><span class="muted">${advice.line}</span>${advice.text ? html`<br />${advice.text}` : null}</p>` : null}
      </section>`)
      : html`<p class="muted">${t('help.missing')}</p>`}
  </aside>`;
}
