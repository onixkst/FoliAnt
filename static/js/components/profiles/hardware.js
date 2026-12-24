// Готовые профили под сочетания VRAM + ОЗУ: накладываются на текущие настройки, пути и документы не затрагиваются.
import { html, useEffect, useState } from '../../lib.js';
import { toast, reportError } from '../../store.js';
import { t } from '../../i18n.js';
import { get, post } from '../../api.js';
import { HelpButton } from '../common.js';
import { refreshSettings } from '../../profiles-api.js';

const SUMMARY_KEYS = ['num_ctx', 'window_size', 'overlap', 'parallel', 'final_num_predict', 'top_k', 'hybrid_top_k', 'kv_cache', 'keep_alive',
  'embed_batch', 'docling_threads', 'portion_pages', 'keep_warm_min', 'unload_models', 'unload_ollama_for_docling'];
const COLUMNS = 7;

export const hwName = (p) => t('hwp.name', { vram: p.vram_gb, ram: p.ram_gb });
const showValue = (v) => (typeof v === 'boolean' ? t(v ? 'common.yes' : 'common.no') : v);

function ProfileDetails({ summary }) {
  return html`<tr><td colspan=${COLUMNS}><dl class="kv">${SUMMARY_KEYS.map((k) => html`<dt key=${`t${k}`}>${t(`hwp.k.${k}`)}</dt><dd key=${`d${k}`}>${showValue(summary[k])}</dd>`)}</dl></td></tr>`;
}

function ProfileRow({ p, recommended, open, onApply, onToggle }) {
  const s = p.summary;
  return html`<tr class=${recommended ? 'row-flag' : ''}>
    <td><b>${hwName(p)}</b>${recommended ? html` <span class="cap flag-ok">${t('hwp.recommended')}</span>` : null}</td>
    <td>${s.num_ctx}</td><td>${s.window_size}</td><td>${s.parallel}</td><td>${s.top_k} / ${s.hybrid_top_k}</td>
    <td>${t('hwp.docling_cell', { threads: s.docling_threads, pages: s.portion_pages })}</td>
    <td class="row-actions"><button type="button" class="btn small primary" onClick=${() => onApply(p)}>${t('hwp.apply')}</button>
      <button type="button" class="btn small" aria-expanded=${open} onClick=${onToggle}>${t('hwp.details')}</button></td></tr>
    ${open ? html`<${ProfileDetails} summary=${s} />` : null}`;
}

export function HardwareProfilesCard() {
  const [data, setData] = useState(null);
  const [openId, setOpenId] = useState(null);
  useEffect(() => { get('/hardware-profiles').then(setData).catch(() => {}); }, []);
  if (!data) return null;
  const { detected, profiles } = data;
  const recommended = profiles.find((p) => p.id === detected.recommended);
  const apply = async (p) => {
    if (!window.confirm(t('hwp.confirm', { name: hwName(p) }))) return;
    try {
      const r = await post(`/hardware-profiles/${encodeURIComponent(p.id)}/apply`, {});
      await refreshSettings();
      toast('success', 'hwp.applied', { name: hwName(p), n: r.applied.length });
    } catch (e) { reportError(e); }
  };
  const detectedText = detected.vram_gb ? t('hwp.detected', { vram: detected.vram_gb, ram: detected.ram_gb }) : t('hwp.detected_ram_only', { ram: detected.ram_gb });
  const headers = [t('hwp.col.profile'), 'num_ctx', t('hwp.col.window'), t('hwp.col.parallel'), t('hwp.col.search'), t('hwp.col.docling')];
  return html`<section class="card"><h2>${t('hwp.title')} <${HelpButton} id="hardware_profiles" /></h2>
    <p class="muted small-text">${t('hwp.hint')}</p>
    <p>${detectedText}${recommended ? html` · <b>${t('hwp.recommended_is', { name: hwName(recommended) })}</b>` : null}</p>
    <div class="table-wrap"><table class="table"><thead><tr>${headers.map((h) => html`<th>${h}</th>`)}<th></th></tr></thead>
      <tbody>${profiles.map((p) => html`<${ProfileRow} key=${p.id} p=${p} recommended=${p.id === detected.recommended} open=${openId === p.id}
        onApply=${apply} onToggle=${() => setOpenId(openId === p.id ? null : p.id)} />`)}</tbody></table></div>
  </section>`;
}
