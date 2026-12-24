// Запасной просмотр: фрагмент Markdown с номером страницы (нет PDF-исходника или формат не PDF).
import { html, useEffect, useState } from '../lib.js';
import { t } from '../i18n.js';
import { get } from '../api.js';
import { Icon } from '../icons.js';
import { findRanges, mergeRanges, termRanges, subtractRanges } from './textmatch.js';

function Marked({ text, queries, terms }) {
  const hit = mergeRanges(queries.flatMap((q) => findRanges(text, q)));
  const marks = [...hit.map(([a, b]) => [a, b, 'pdf-hit']), ...subtractRanges(termRanges(text, terms), hit).map(([a, b]) => [a, b, 'pdf-term'])]
    .sort((x, y) => x[0] - y[0]);
  const out = [];
  let pos = 0;
  for (const [a, b, cls] of marks) {
    if (a > pos) out.push(text.slice(pos, a));
    out.push(html`<mark class=${cls}>${text.slice(a, b)}</mark>`);
    pos = b;
  }
  out.push(text.slice(pos));
  return html`<pre class="md-text">${out}</pre>`;
}

export function MdViewer({ md, page, highlights = [], terms = [] }) {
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
      ${data.paginated ? data.pages.map((p) => html`<${Marked} text=${p.text} queries=${highlights} terms=${terms} />`) : html`<${Marked} text=${data.text} queries=${highlights} terms=${terms} />`}
      ${data.truncated ? html`<p class="muted small-text">${t('viewer.md_truncated')}</p>` : null}
    </div>
  </div>`;
}
