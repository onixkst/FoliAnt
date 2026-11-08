// Документы и отчёт качества: светофор, страницы, привязка исходников.
import { html, useState, useEffect } from '../../lib.js';
import { useStore, toast, reportError } from '../../store.js';
import { t, tn } from '../../i18n.js';
import { post } from '../../api.js';
import { formatDateTime } from '../../format.js';
import { Icon } from '../../icons.js';
import { TrafficLight, HelpButton } from '../common.js';
import { pickPaths, nativeAvailable, pickNative } from '../filepicker.js';
import { loadDocs } from '../../docling-api.js';
import { QualityDetail } from './quality.js';

const baseName = (p) => p.split(/[\\/]/).pop();
const QUALITY_LEVELS = ['green', 'yellow', 'red'];

function SourceCell({ doc }) {
  if (!doc.src_path) return t('docling.no_source');
  return doc.src_exists ? doc.src_name : html`<span class="err-text">${doc.src_name} — ${t('docling.src_missing')}</span>`;
}

function QualityCell({ doc }) {
  const q = doc.quality || {};
  const level = QUALITY_LEVELS.includes(q.level) ? q.level : 'yellow';
  return html`<${TrafficLight} level=${level} label=${doc.paginated ? t(`docling.quality.${level}`) : t('docling.quality.n_a')} />
    ${q.suspicious?.length ? html` <span class="muted">${tn('docling.suspicious', q.suspicious.length)}</span>` : null}`;
}

function DocRow({ doc, caps }) {
  const [open, setOpen] = useState(false);
  const canRedo = caps?.page_range !== false && doc.src_exists;
  return html`<tr class="doc-row"><td><button type="button" class="icon-btn" aria-expanded=${open} aria-label=${t('docling.expand')} onClick=${() => setOpen(!open)}>
        <${Icon} name=${open ? 'down' : 'right'} size=${16} /></button></td>
    <td><b>${doc.md_name}</b>${!doc.md_exists ? html` <span class="err-text">${t('docling.md_missing')}</span>` : null}</td>
    <td class="muted"><${SourceCell} doc=${doc} /></td>
    <td>${doc.pages ?? '—'}</td>
    <td><${QualityCell} doc=${doc} /></td>
    <td class="muted">${formatDateTime(doc.converted_at)}</td></tr>
    ${open ? html`<tr class="doc-detail"><td></td><td colspan="5"><${QualityDetail} doc=${doc} pages=${doc.quality?.pages || []} canRedo=${canRedo} /></td></tr>` : null}`;
}

// Привязка исходных файлов: выбрать папку, программа сопоставит PDF с готовыми Markdown.
async function bindSources() {
  const picked = nativeAvailable() ? await pickNative({ mode: 'folder' }) : await pickPaths({ mode: 'folder', title: t('docling.bind_pick') });
  if (!picked || !picked[0]) return;
  try {
    const res = await post('/docling/bind', { src_root: picked[0] });
    toast(res.bound.length ? 'success' : 'info', 'docling.toast.bound', { n: res.bound.length, amb: res.ambiguous.length, miss: res.missing.length });
    await loadDocs();
  } catch (e) { reportError(e); }
}

export function DocsCard() {
  const docs = useStore((s) => s.docling?.docs) || [];
  const caps = useStore((s) => s.docling?.spec?.capabilities);
  useStore((s) => s.rev);
  const [query, setQuery] = useState('');
  useEffect(() => { loadDocs().catch(() => {}); }, []);
  const needle = query.toLowerCase();
  const shown = docs.map((d) => ({ ...d, md_name: baseName(d.md_path), src_name: d.src_path ? baseName(d.src_path) : '' }))
    .filter((d) => !needle || d.md_name.toLowerCase().includes(needle) || d.src_name.toLowerCase().includes(needle));
  const columns = ['md', 'src', 'pages', 'quality', 'converted'];
  return html`<section class="card"><h2>${t('docling.docs')} <span class="muted">(${docs.length})</span></h2>
    <div class="toolbar"><input type="search" class="input" placeholder=${t('docling.docs_search')} aria-label=${t('docling.docs_search')} value=${query} onInput=${(e) => setQuery(e.target.value)} />
      <button type="button" class="btn" onClick=${bindSources}>${t('docling.bind')}</button> <${HelpButton} id="bind_sources" /></div>
    ${shown.length === 0 ? html`<p class="muted pad">${t('docling.docs_empty')}</p>` : html`
      <div class="table-wrap"><table class="table"><thead><tr><th></th>${columns.map((c) => html`<th>${t(`docling.col.${c}`)}</th>`)}</tr></thead>
        <tbody>${shown.map((d) => html`<${DocRow} doc=${d} caps=${caps} key=${d.id} />`)}</tbody></table></div>`}
  </section>`;
}
