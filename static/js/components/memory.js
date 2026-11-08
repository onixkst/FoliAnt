// Память машины: ОЗУ целиком, ОЗУ процессов программы, модели в Ollama и кнопки «освободить».
import { html, useEffect, useState } from '../lib.js';
import { t } from '../i18n.js';
import { get, post } from '../api.js';
import { toast } from '../store.js';
import { HelpButton } from './common.js';
import { formatBytes } from '../format.js';

const REFRESH_MS = 5000;
const gb = (mb) => (mb / 1024).toFixed(mb >= 1024 ? 1 : 2);
const sizeGb = (mb) => `${gb(mb)} ${t('size.gb')}`;

// Данные /system/memory с периодическим обновлением.
export function useMemoryData() {
  const [data, setData] = useState(null);
  const refresh = () => get('/system/memory').then(setData).catch(() => {});
  useEffect(() => { refresh(); const id = setInterval(refresh, REFRESH_MS); return () => clearInterval(id); }, []);
  return [data, refresh];
}

// Заполнение полосы ОЗУ: обычный цвет, жёлтый от 80 %, красный от 92 %.
const ramFill = (percent) => (percent >= 92 ? 'fill-failed' : percent >= 80 ? 'fill-warn' : '');

function Stat({ label, value }) {
  return html`<div class="ram-stat"><span class="muted">${label}</span><b>${value}</b></div>`;
}

export function RamCard({ data }) {
  const ram = data && data.ram;
  if (!ram) return null;
  return html`<section class="card"><h2>${t('memory.ram.title')} <${HelpButton} id="ram_use" /></h2>
    <div class="progress" role="progressbar" aria-label=${t('memory.ram.bar')} aria-valuemin="0" aria-valuemax="100" aria-valuenow=${Math.round(ram.percent)}>
      <span class=${`progress-fill ${ramFill(ram.percent)}`} ref=${(el) => el && el.style.setProperty('--p', `${ram.percent}%`)}></span></div>
    <div class="ram-stats">
      <${Stat} label=${t('memory.ram.total')} value=${sizeGb(ram.total_mb)} />
      <${Stat} label=${t('memory.ram.used')} value=${`${sizeGb(ram.used_mb)} (${Math.round(ram.percent)} %)`} />
      <${Stat} label=${t('memory.ram.available')} value=${sizeGb(ram.available_mb)} />
      <${Stat} label=${t('memory.ram.app')} value=${sizeGb(data.total_mb)} />
      ${ram.swap_total_mb ? html`<${Stat} label=${t('memory.ram.swap')} value=${`${sizeGb(ram.swap_used_mb)} / ${sizeGb(ram.swap_total_mb)}`} />` : null}
    </div></section>`;
}

export function MemoryCard({ data: m, refresh }) {
  if (!m) return null;
  const release = async (target) => {
    try { await post('/system/release', { target }); toast('success', 'memory.released'); }
    catch (e) { toast('error', 'toast.command_failed', { reason: e.detail?.message || e.message }); }
    refresh();
  };
  const rows = m.processes.filter((p) => p.label !== 'ollama_external');
  const ext = m.processes.filter((p) => p.label === 'ollama_external');
  return html`<section class="card"><h2>${t('memory.title')} <${HelpButton} id="memory_use" /></h2>
    <div class="table-wrap"><table class="table"><thead><tr><th>${t('memory.col.process')}</th><th>${t('memory.col.ram')}</th></tr></thead><tbody>
      ${rows.map((p) => html`<tr key=${p.pid}><td>${t(`memory.label.${p.label}`)} <span class="muted small-text">${p.name} · ${p.pid}</span></td><td>${sizeGb(p.rss_mb)}</td></tr>`)}
      <tr><td><b>${t('memory.total')}</b></td><td><b>${sizeGb(m.total_mb)}</b></td></tr>
      ${ext.map((p) => html`<tr key=${p.pid} class="muted"><td>${t('memory.label.ollama_external')} <span class="small-text">${p.name} · ${p.pid}</span></td><td>${sizeGb(p.rss_mb)}</td></tr>`)}
    </tbody></table></div>
    <p class="muted small-text">${t('memory.docling_state', { state: t(`memory.worker.${m.docling_worker}`), min: m.keep_warm_min })}</p>
    ${m.ollama_models.length ? html`<p class="small-text">${t('memory.ollama_loaded')}: ${m.ollama_models.map((o) => `${o.name} (${formatBytes(o.size)}, VRAM ${formatBytes(o.size_vram)})`).join('; ')}</p>`
      : html`<p class="muted small-text">${t('memory.ollama_none')}</p>`}
    <div class="row first">
      <button type="button" class="btn small" disabled=${m.docling_worker === 'stopped' || m.docling_busy} onClick=${() => release('docling')}>${t('memory.release_docling')}</button>
      <button type="button" class="btn small" disabled=${!m.ollama_models.length} onClick=${() => release('ollama')}>${t('memory.release_ollama')}</button>
      <button type="button" class="btn small primary" onClick=${() => release('all')}>${t('memory.release_all')}</button>
    </div></section>`;
}
