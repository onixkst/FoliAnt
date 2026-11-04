// Документы и отчёт качества (п. 6.6–6.7 ТЗ): светофор, страницы, «Переделать с OCR», «Отметить как нормальную», привязка исходников.
import { html, useState, useEffect } from '../../lib.js';
import { useStore, toast } from '../../store.js';
import { t, tn, has } from '../../i18n.js';
import { get, post } from '../../api.js';
import { formatDateTime } from '../../format.js';
import { Icon } from '../../icons.js';
import { TrafficLight, HelpButton } from '../common.js';
import { pickPaths, nativeAvailable, pickNative } from '../filepicker.js';
import { loadDocs } from '../../docling-api.js';

const LEVEL_TL = { green: 'green', yellow: 'yellow', red: 'red' };

function PageText({ doc, page, onClose }) {
  const [data, setData] = useState(null);
  useEffect(() => { get(`/docling/docs/${doc.id}/page/${page}`).then(setData).catch(() => setData({ text: '', exists: false })); }, [doc.id, page]);
  return html`<div class="modal-backdrop" onMouseDown=${(e) => { if (e.target === e.currentTarget) onClose(); }}>
    <div class="modal" role="dialog" aria-modal="true" aria-label=${t('docling.page_text')}>
      <header class="modal-head"><h2>${t('docling.page_text')}: ${doc.md_name} · ${t('docling.page_n', { n: page })}</h2>
        <button type="button" class="icon-btn" aria-label=${t('common.close')} onClick=${onClose}><${Icon} name="x" /></button></header>
      <div class="pad"><pre class="mono-box tall">${data ? (data.exists ? data.text : t('docling.page_empty')) : '…'}</pre></div></div></div>`;
}

function DocRow({ doc, caps }) {
  const [open, setOpen] = useState(false);
  const [sel, setSel] = useState([]);
  const [view, setView] = useState(null);
  const q = doc.quality || {};
  const pages = q.pages || [];
  const canRedo = caps?.page_range !== false && doc.src_exists;
  const act = async (path, body, okKey) => {
    try { await post(path, body); if (okKey) toast('success', okKey); await loadDocs(); } catch (e) { toast('error', 'toast.command_failed', { reason: e.detail?.message || e.message }); }
  };
  const flagged = pages.filter((p) => p.flags.length && !p.ok).map((p) => p.page);
  return html`<tr key=${doc.id} class="doc-row"><td><button type="button" class="icon-btn" aria-expanded=${open} aria-label=${t('docling.expand')} onClick=${() => setOpen(!open)}>
        <${Icon} name=${open ? 'down' : 'right'} size=${16} /></button></td>
    <td><b>${doc.md_name}</b>${!doc.md_exists ? html` <span class="err-text">${t('docling.md_missing')}</span>` : null}</td>
    <td class="muted">${doc.src_path ? (doc.src_exists ? doc.src_name : html`<span class="err-text">${doc.src_name} — ${t('docling.src_missing')}</span>`) : t('docling.no_source')}</td>
    <td>${doc.pages ?? '—'}</td>
    <td><${TrafficLight} level=${LEVEL_TL[q.level] || 'yellow'} label=${doc.paginated ? t(`docling.quality.${q.level || 'yellow'}`) : t('docling.quality.n_a')} />
      ${q.suspicious?.length ? html` <span class="muted">${tn('docling.suspicious', q.suspicious.length)}</span>` : null}</td>
    <td class="muted">${formatDateTime(doc.converted_at)}</td></tr>
    ${open ? html`<tr class="doc-detail"><td></td><td colspan="5">
      ${pages.length ? html`<div class="row first">
          <button type="button" class="btn small primary" disabled=${!sel.length || !canRedo} title=${canRedo ? '' : t('docling.redo_unavailable')}
            onClick=${() => act(`/docling/docs/${doc.id}/redo`, { pages: sel }, 'docling.toast.redo_started')}>${t('docling.redo')}</button>
          <button type="button" class="btn small" disabled=${!sel.length} onClick=${() => act(`/docling/docs/${doc.id}/page-ok`, { pages: sel, ok: true })}>${t('docling.mark_ok')}</button>
          <button type="button" class="btn small" onClick=${() => setSel(flagged)}>${t('docling.select_suspicious')}</button>
          <${HelpButton} id="quality_report" />
          ${!canRedo && !doc.src_exists ? html`<span class="muted">${t('docling.redo_no_source')}</span>` : null}</div>
        <div class="table-wrap"><table class="table pages-table"><thead><tr><th></th><th>${t('docling.col.page')}</th><th>${t('docling.col.chars')}</th><th>${t('docling.col.flags')}</th><th></th></tr></thead>
          <tbody>${pages.map((p) => html`<tr key=${p.page} class=${p.flags.length && !p.ok ? 'row-flag' : ''}>
            <td><input type="checkbox" checked=${sel.includes(p.page)} aria-label=${t('docling.page_n', { n: p.page })}
              onChange=${(e) => setSel(e.target.checked ? [...sel, p.page] : sel.filter((x) => x !== p.page))} /></td>
            <td>${p.page}</td><td>${p.chars}</td>
            <td>${p.flags.map((f) => html`<span class=${`cap flag-${f}`}>${t(`docling.flag.${f}`)}</span>`)}${p.ok ? html`<span class="cap flag-ok">${t('docling.flag.ok')}</span>` : null}</td>
            <td class="row-actions"><button type="button" class="btn small" onClick=${() => setView(p.page)}>${t('docling.show_text')}</button></td></tr>`)}</tbody></table></div>`
        : html`<p class="muted">${t('docling.no_quality')}</p>`}
      ${view ? html`<${PageText} doc=${doc} page=${view} onClose=${() => setView(null)} />` : null}</td></tr>` : null}`;
}

export function DocsCard() {
  const docs = useStore((s) => s.docling?.docs) || [];
  const caps = useStore((s) => s.docling?.spec?.capabilities);
  useStore((s) => s.rev);
  const [q, setQ] = useState('');
  useEffect(() => { loadDocs().catch(() => {}); }, []);
  const bind = async () => {
    const r = nativeAvailable() ? await pickNative({ mode: 'folder' }) : await pickPaths({ mode: 'folder', title: t('docling.bind_pick') });
    if (!r || !r[0]) return;
    try {
      const res = await post('/docling/bind', { src_root: r[0] });
      toast(res.bound.length ? 'success' : 'info', 'docling.toast.bound', { n: res.bound.length, amb: res.ambiguous.length, miss: res.missing.length });
      await loadDocs();
    } catch (e) { toast('error', 'toast.command_failed', { reason: e.detail?.message || e.message }); }
  };
  const shown = docs.map((d) => ({ ...d, md_name: d.md_path.split(/[\\/]/).pop(), src_name: d.src_path ? d.src_path.split(/[\\/]/).pop() : '' }))
    .filter((d) => !q || d.md_name.toLowerCase().includes(q.toLowerCase()) || d.src_name.toLowerCase().includes(q.toLowerCase()));
  return html`<section class="card"><h2>${t('docling.docs')} <span class="muted">(${docs.length})</span></h2>
    <div class="toolbar"><input type="search" class="input" placeholder=${t('docling.docs_search')} aria-label=${t('docling.docs_search')} value=${q} onInput=${(e) => setQ(e.target.value)} />
      <button type="button" class="btn" onClick=${bind}>${t('docling.bind')}</button> <${HelpButton} id="bind_sources" /></div>
    ${shown.length === 0 ? html`<p class="muted pad">${t('docling.docs_empty')}</p>` : html`
      <div class="table-wrap"><table class="table"><thead><tr><th></th><th>${t('docling.col.md')}</th><th>${t('docling.col.src')}</th><th>${t('docling.col.pages')}</th>
        <th>${t('docling.col.quality')}</th><th>${t('docling.col.converted')}</th></tr></thead>
        <tbody>${shown.map((d) => html`<${DocRow} doc=${d} caps=${caps} key=${d.id} />`)}</tbody></table></div>`}
  </section>`;
}
