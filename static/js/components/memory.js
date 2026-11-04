// Кто занимает память (ОЗУ процессов программы и модели в Ollama) и кнопки «освободить».
import { html, useEffect, useState } from '../lib.js';
import { t } from '../i18n.js';
import { get, post } from '../api.js';
import { toast } from '../store.js';
import { HelpButton } from './common.js';
import { formatBytes } from '../format.js';

const gb = (mb) => (mb / 1024).toFixed(mb >= 1024 ? 1 : 2);

export function MemoryCard() {
  const [m, setM] = useState(null);
  const refresh = () => get('/system/memory').then(setM).catch(() => {});
  useEffect(() => { refresh(); const id = setInterval(refresh, 5000); return () => clearInterval(id); }, []);
  const release = async (target) => {
    try { await post('/system/release', { target }); toast('success', 'memory.released'); }
    catch (e) { toast('error', 'toast.command_failed', { reason: e.detail?.message || e.message }); }
    refresh();
  };
  if (!m) return null;
  const rows = m.processes.filter((p) => p.label !== 'ollama_external');
  const ext = m.processes.filter((p) => p.label === 'ollama_external');
  return html`<section class="card"><h2>${t('memory.title')} <${HelpButton} id="memory_use" /></h2>
    <div class="table-wrap"><table class="table"><thead><tr><th>${t('memory.col.process')}</th><th>${t('memory.col.ram')}</th></tr></thead><tbody>
      ${rows.map((p) => html`<tr key=${p.pid}><td>${t(`memory.label.${p.label}`)} <span class="muted small-text">${p.name} · ${p.pid}</span></td><td>${gb(p.rss_mb)} ${t('size.gb')}</td></tr>`)}
      <tr><td><b>${t('memory.total')}</b></td><td><b>${gb(m.total_mb)} ${t('size.gb')}</b></td></tr>
      ${ext.map((p) => html`<tr key=${p.pid} class="muted"><td>${t('memory.label.ollama_external')} <span class="small-text">${p.name} · ${p.pid}</span></td><td>${gb(p.rss_mb)} ${t('size.gb')}</td></tr>`)}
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
