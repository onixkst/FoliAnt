// Запасной просмотр: фрагмент Markdown с номером страницы (нет PDF-исходника или формат не PDF) — п. 9.4 ТЗ.
import { html, useEffect, useState } from '../lib.js';
import { t } from '../i18n.js';
import { get } from '../api.js';
import { Icon } from '../icons.js';
import { findRanges, segments } from './textmatch.js';

function Marked({ text, queries }) {
  const ranges = queries.flatMap((q) => findRanges(text, q));
  return html`<pre class="md-text">${segments(text, ranges).map((s) => (s.hit ? html`<mark class="pdf-hit">${s.text}</mark>` : s.text))}</pre>`;
}

export function MdViewer({ md, page, highlights = [] }) {
  const [num, setNum] = useState(page || 1);
  const [data, setData] = useState(null);
  useEffect(() => { if (page) setNum(page); }, [page, md]);
  useEffect(() => {
    let alive = true;
    setData(null);
    get(`/viewer/md?md=${encodeURIComponent(md)}&page=${num}`).then((d) => alive && setData(d)).catch(() => alive && setData({ error: true }));
    return () => { alive = false; };
  }, [md, num]);
  if (!data) return html`<div class="pdf-msg muted">${t('viewer.loading')}</div>`;
  if (data.error) return html`<div class="pdf-msg err-text">${t('viewer.md_error')}</div>`;
  const [lo, hi] = data.available || [1, 1];
  return html`<div class="pdf-viewer md-viewer">
    <div class="pdf-bar">
      ${data.paginated ? html`
        <button type="button" class="icon-btn" aria-label=${t('viewer.prev')} disabled=${num <= lo} onClick=${() => setNum(Math.max(lo, num - 1))}><${Icon} name="left" size=${16} /></button>
        <input class="input pdf-page" type="number" min=${lo} max=${hi} value=${num} aria-label=${t('viewer.page')} onChange=${(e) => setNum(Number(e.target.value) || lo)} />
        <span class="muted">${t('viewer.of', { n: hi })}</span>
        <button type="button" class="icon-btn" aria-label=${t('viewer.next')} disabled=${num >= hi} onClick=${() => setNum(Math.min(hi, num + 1))}><${Icon} name="right" size=${16} /></button>`
        : html`<span class="muted">${t('viewer.md_no_pages')}</span>`}
    </div>
    <div class="pdf-scroll">
      ${data.paginated && !data.pages.length ? html`<div class="pdf-msg muted">${t('viewer.md_page_empty')}</div>` : null}
      ${data.paginated ? data.pages.map((p) => html`<${Marked} text=${p.text} queries=${highlights} />`) : html`<${Marked} text=${data.text} queries=${highlights} />`}
      ${data.truncated ? html`<p class="muted small-text">${t('viewer.md_truncated')}</p>` : null}
    </div>
  </div>`;
}
