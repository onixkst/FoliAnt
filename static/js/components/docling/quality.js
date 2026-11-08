// Отчёт качества одного документа: страницы с флагами, «Переделать с OCR», «Отметить как нормальную», просмотр текста страницы.
import { html, useEffect, useState } from '../../lib.js';
import { toast, reportError } from '../../store.js';
import { t } from '../../i18n.js';
import { get, post } from '../../api.js';
import { Icon } from '../../icons.js';
import { HelpButton } from '../common.js';
import { loadDocs } from '../../docling-api.js';

function PageText({ doc, page, onClose }) {
  const [data, setData] = useState(null);
  useEffect(() => { get(`/docling/docs/${doc.id}/page/${page}`).then(setData).catch(() => setData({ text: '', exists: false })); }, [doc.id, page]);
  return html`<div class="modal-backdrop" onMouseDown=${(e) => { if (e.target === e.currentTarget) onClose(); }}>
    <div class="modal" role="dialog" aria-modal="true" aria-label=${t('docling.page_text')}>
      <header class="modal-head"><h2>${t('docling.page_text')}: ${doc.md_name} · ${t('docling.page_n', { n: page })}</h2>
        <button type="button" class="icon-btn" aria-label=${t('common.close')} onClick=${onClose}><${Icon} name="x" /></button></header>
      <div class="pad"><pre class="mono-box tall">${data ? (data.exists ? data.text : t('docling.page_empty')) : '…'}</pre></div></div></div>`;
}

const isFlagged = (p) => p.flags.length > 0 && !p.ok;

function PageRow({ p, checked, onCheck, onShow }) {
  return html`<tr class=${isFlagged(p) ? 'row-flag' : ''}>
    <td><input type="checkbox" checked=${checked} aria-label=${t('docling.page_n', { n: p.page })} onChange=${(e) => onCheck(p.page, e.target.checked)} /></td>
    <td>${p.page}</td><td>${p.chars}</td>
    <td>${p.flags.map((f) => html`<span class=${`cap flag-${f}`}>${t(`docling.flag.${f}`)}</span>`)}${p.ok ? html`<span class="cap flag-ok">${t('docling.flag.ok')}</span>` : null}</td>
    <td class="row-actions"><button type="button" class="btn small" onClick=${() => onShow(p.page)}>${t('docling.show_text')}</button></td></tr>`;
}

export function QualityDetail({ doc, pages, canRedo }) {
  const [selected, setSelected] = useState([]);
  const [viewPage, setViewPage] = useState(null);
  if (!pages.length) return html`<p class="muted">${t('docling.no_quality')}</p>`;
  const act = async (path, body, okKey) => {
    try { await post(path, body); if (okKey) toast('success', okKey); await loadDocs(); } catch (e) { reportError(e); }
  };
  const check = (page, on) => setSelected(on ? [...selected, page] : selected.filter((x) => x !== page));
  const none = !selected.length;
  const columns = ['page', 'chars', 'flags'];
  return html`<div class="row first">
      <button type="button" class="btn small primary" disabled=${none || !canRedo} title=${canRedo ? '' : t('docling.redo_unavailable')}
        onClick=${() => act(`/docling/docs/${doc.id}/redo`, { pages: selected }, 'docling.toast.redo_started')}>${t('docling.redo')}</button>
      <button type="button" class="btn small" disabled=${none} onClick=${() => act(`/docling/docs/${doc.id}/page-ok`, { pages: selected, ok: true })}>${t('docling.mark_ok')}</button>
      <button type="button" class="btn small" onClick=${() => setSelected(pages.filter(isFlagged).map((p) => p.page))}>${t('docling.select_suspicious')}</button>
      <${HelpButton} id="quality_report" />
      ${!canRedo && !doc.src_exists ? html`<span class="muted">${t('docling.redo_no_source')}</span>` : null}</div>
    <div class="table-wrap"><table class="table pages-table"><thead><tr><th></th>${columns.map((c) => html`<th>${t(`docling.col.${c}`)}</th>`)}<th></th></tr></thead>
      <tbody>${pages.map((p) => html`<${PageRow} key=${p.page} p=${p} checked=${selected.includes(p.page)} onCheck=${check} onShow=${setViewPage} />`)}</tbody></table></div>
    ${viewPage ? html`<${PageText} doc=${doc} page=${viewPage} onClose=${() => setViewPage(null)} />` : null}`;
}
