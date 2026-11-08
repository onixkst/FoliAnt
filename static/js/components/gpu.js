// Видеокарта: объём и свободная память, выбор карты и ручной ввод VRAM, если nvidia-smi недоступен.
import { html, useState } from '../lib.js';
import { useStore } from '../store.js';
import { t } from '../i18n.js';
import { Icon } from '../icons.js';
import { HelpButton, TrafficLight, UsageBar } from './common.js';
import { loadGpu, saveSetting } from '../models-api.js';

export function GpuCard({ gpu }) {
  const manual = useStore((s) => s.settings['gpu.manual_vram_gb']);
  const index = useStore((s) => s.settings['gpu.index']);
  const [draft, setDraft] = useState(null);
  if (!gpu) return null;
  const g = gpu.gpus && gpu.gpus[Math.min(index, gpu.gpus.length - 1)];
  const free = g ? g.free_mb / 1024 : null;
  const level = !g ? 'yellow' : free > 2 ? 'green' : free > 0.7 ? 'yellow' : 'red';
  const usedPercent = g && g.total_mb ? (100 * (g.total_mb - g.free_mb)) / g.total_mb : 0;
  return html`<section class="card"><h2>${t('models.gpu')} <${HelpButton} id="manual_vram" /></h2>
    ${g ? html`<div class="gpu-row">
        <${TrafficLight} level=${level} label=${g.name} />
        <span>${t('models.gpu.total')}: <b>${(g.total_mb / 1024).toFixed(1)} ${t('size.gb')}</b></span>
        <span>${t('models.gpu.used')}: <b>${((g.total_mb - g.free_mb) / 1024).toFixed(1)} ${t('size.gb')} (${Math.round(usedPercent)} %)</b></span>
        <span>${t('models.gpu.free')}: <b>${(g.free_mb / 1024).toFixed(1)} ${t('size.gb')}</b></span>
        ${gpu.held_by_ollama_gb ? html`<span>${t('models.gpu.held')}: <b>${gpu.held_by_ollama_gb} ${t('size.gb')}</b></span>` : null}
      </div>
      <${UsageBar} percent=${usedPercent} label=${t('models.gpu.bar')} />
      ${gpu.gpus.length > 1 ? html`<label class="inline">${t('models.gpu.pick')}
        <select class="input" value=${index} onChange=${(e) => saveSetting('gpu.index', Number(e.target.value))}>
          ${gpu.gpus.map((x) => html`<option value=${x.index}>${x.index}: ${x.name}</option>`)}</select></label>` : null}`
      : html`<p><${Icon} name="info" size=${16} /> ${t(`models.gpu.state.${gpu.state}`)}</p><p class="muted">${gpu.message}</p>`}
    <div class="row"><label class="inline">${t('models.gpu.manual')}
      <input class="input narrow" type="number" min="0" max="512" step="0.5" placeholder=${t('param.auto')} value=${draft ?? (manual || '')}
        disabled=${Boolean(g)} onInput=${(e) => setDraft(e.target.value)}
        onBlur=${() => { if (draft !== null) { saveSetting('gpu.manual_vram_gb', Number(draft || 0)); setDraft(null); loadGpu(true); } }} /> ${t('size.gb')}</label>
      <button type="button" class="btn small" onClick=${() => loadGpu(true)}>${t('models.refresh')}</button></div>
  </section>`;
}
