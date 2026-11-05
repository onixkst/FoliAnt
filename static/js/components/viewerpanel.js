// Панель просмотра источника справа от результатов: PDF на нужной странице, иначе фрагмент Markdown.
import { html, useEffect, useState } from '../lib.js';
import { t } from '../i18n.js';
import { get, post } from '../api.js';
import { toast } from '../store.js';
import { Icon } from '../icons.js';
import { pushCloser } from '../hotkeys.js';
import { PdfViewer } from '../viewer/pdfviewer.js';
import { MdViewer } from '../viewer/mdviewer.js';

// target: { md, name, page, highlights: [строки для подсветки] }
export function ViewerPanel({ target, onClose }) {
  const [info, setInfo] = useState(null);
  const [forceMd, setForceMd] = useState(false);
  const [failed, setFailed] = useState(false);
  useEffect(() => pushCloser(onClose), []);
  useEffect(() => {
    let alive = true;
    setInfo(null); setFailed(false); setForceMd(false);
    get(`/viewer/source?md=${encodeURIComponent(target.md)}`).then((i) => alive && setInfo(i)).catch(() => alive && setInfo({ kind: 'md' }));
    return () => { alive = false; };
  }, [target.md]);
  const usePdf = info && info.kind === 'pdf' && !forceMd && !failed;
  const reason = info && !usePdf ? (failed ? 'failed' : forceMd ? 'chosen' : info.kind) : null;
  const FB = { failed: 'viewer.fb_failed', missing: 'viewer.fb_missing', other: 'viewer.fb_notpdf', md: 'viewer.fb_nosource' };
  return html`<aside class="viewer-panel" role="complementary" aria-label=${t('viewer.title')}>
    <header class="viewer-head">
      <div class="viewer-title"><b>${target.name}</b>${target.page ? html` <span class="muted">· ${t('viewer.page_n', { n: target.page })}</span>` : null}</div>
      ${info && info.kind === 'pdf' ? html`<button type="button" class="btn small" onClick=${() => { setForceMd(!forceMd); setFailed(false); }}>${forceMd ? t('viewer.show_pdf') : t('viewer.show_md')}</button>` : null}
      ${info && info.doc_id && (info.kind === 'pdf' || info.kind === 'other') ? html`<button type="button" class="btn small" title=${t('viewer.open_external_hint')}
        onClick=${() => post(`/viewer/open/${info.doc_id}`, {}).catch((e) => toast('error', 'toast.command_failed', { reason: e.detail?.message || e.message }))}>${t('viewer.open_external')}</button>` : null}
      <button type="button" class="icon-btn" aria-label=${t('common.close')} onClick=${onClose}><${Icon} name="x" /></button>
    </header>
    ${reason && FB[reason] ? html`<div class="viewer-note"><${Icon} name="info" size=${14} /> ${t(FB[reason], { src: info.src_name || '' })}</div>` : null}
    ${!info ? html`<div class="pdf-msg muted">${t('viewer.loading')}</div>`
      : usePdf ? html`<${PdfViewer} key=${info.doc_id} docId=${info.doc_id} page=${target.page} pageHi=${target.pageHi} highlights=${target.highlights || []} terms=${target.terms || []} onFailed=${() => setFailed(true)} />`
      : html`<${MdViewer} md=${target.md} page=${target.page} highlights=${target.highlights || []} terms=${target.terms || []} />`}
  </aside>`;
}
