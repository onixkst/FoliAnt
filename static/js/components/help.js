import { html, useEffect } from '../lib.js';
import { useStore, setState, state } from '../store.js';
import { t, helpEntry } from '../i18n.js';
import { Icon } from '../icons.js';
import { loadGpu } from '../models-api.js';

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
    const onKey = (e) => { if (e.key === 'Escape') setState({ help: null }); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [id]);
  if (!id) return null;
  const entry = helpEntry(id);
  const advice = entry && (entry.recommend_8gb || entry.recommend_12gb) ? gpuAdvice(entry, gpu) : null;
  return html`<aside class="help-panel" role="complementary" aria-label=${t('help.title')}>
    <div class="help-head"><h2>${entry ? entry.title : id}</h2>
      <button type="button" class="icon-btn" autofocus aria-label=${t('common.close')}
              onClick=${() => setState({ help: null })}><${Icon} name="x" /></button></div>
    ${entry ? SECTIONS.filter((k) => entry[k] && entry[k] !== '—').map((k) => html`
      <section><h3>${t(`help.section.${k}`)}</h3><p>${entry[k]}</p>
        ${k === 'recommend' && advice ? html`<p class="gpu-advice"><span class="muted">${advice.line}</span>${advice.text ? html`<br />${advice.text}` : null}</p>` : null}
      </section>`)
      : html`<p class="muted">${t('help.missing')}</p>`}
  </aside>`;
}
