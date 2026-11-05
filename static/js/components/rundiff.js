// Сравнение двух запусков поиска: сколько находок совпало, что найдено только в одном из запусков, итоги рядом.
import { html, useEffect, useState } from '../lib.js';
import { t } from '../i18n.js';
import { get } from '../api.js';
import { Icon } from '../icons.js';
import { formatDateTime } from '../format.js';
import { Segmented } from './common.js';
import { pushCloser } from '../hotkeys.js';

const FILTERS = ['all', 'both', 'only_a', 'only_b'];

function RunHead({ label, run }) {
  return html`<div class="rundiff-head"><b>${label}</b> ${run.model || ''} · ${t(`search.mode.${run.mode || 'scan'}`)}
    <div class="muted small-text">${formatDateTime(run.created)} · ${t('rundiff.found', { n: run.found })}</div></div>`;
}

export function RunDiff({ a, b, onClose }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const [filter, setFilter] = useState('all');
  useEffect(() => pushCloser(onClose), []);
  useEffect(() => {
    get(`/history/compare?a=${encodeURIComponent(a)}&b=${encodeURIComponent(b)}`).then(setData).catch((e) => setError(e.detail?.message || e.message));
  }, [a, b]);
  const rows = data ? data.rows.filter((r) => filter === 'all' || r.cls === filter) : [];
  return html`<div class="modal-backdrop" onMouseDown=${(e) => { if (e.target === e.currentTarget) onClose(); }}>
    <div class="modal rundiff" role="dialog" aria-label=${t('rundiff.title')}>
      <div class="modal-head"><h2>${t('rundiff.title')}</h2>
        <button type="button" class="icon-btn" aria-label=${t('common.close')} onClick=${onClose}><${Icon} name="x" /></button></div>
      <div class="rundiff-body">
        ${error ? html`<div class="banner err">${error}</div>` : null}
        ${!data && !error ? html`<p class="muted">${t('viewer.loading')}</p>` : null}
        ${data ? html`
          <div class="rundiff-heads"><${RunHead} label="A" run=${data.a} /><${RunHead} label="B" run=${data.b} /></div>
          <p class="rundiff-counts">${t('rundiff.counts', { both: data.counts.both, only_a: data.counts.only_a, only_b: data.counts.only_b })}
            ${data.avg_similarity !== null ? html` · ${t('rundiff.similarity', { pct: Math.round(data.avg_similarity * 100) })}` : null}
            ${data.final_similarity !== null ? html` · ${t('rundiff.final_similarity', { pct: Math.round(data.final_similarity * 100) })}` : null}</p>
          ${data.a.question !== data.b.question ? html`<div class="banner warn">${t('rundiff.questions_differ')}</div>` : null}
          <details class="adv-details"><summary>${t('rundiff.finals')}</summary>
            <div class="rundiff-cols"><div><h4>A</h4><div class="mono-box">${data.a.final_text || t('rundiff.no_final')}</div></div>
              <div><h4>B</h4><div class="mono-box">${data.b.final_text || t('rundiff.no_final')}</div></div></div></details>
          <${Segmented} value=${filter} ariaLabel=${t('rundiff.filter')} onChange=${setFilter}
            options=${FILTERS.map((f) => ({ value: f, label: t(`rundiff.filter.${f}`) }))} />
          <table class="table"><thead><tr><th>${t('res.col.doc')}</th><th>${t('rundiff.col.class')}</th><th>A</th><th>B</th></tr></thead>
            <tbody>${rows.map((r, i) => html`<tr key=${i}><td>${r.doc}<div class="muted small-text">${r.where_a || r.where_b}</div></td>
              <td><span class=${`badge rd-${r.cls}`}>${t(`rundiff.filter.${r.cls}`)}</span>${r.similarity !== null ? html`<div class="muted small-text">${Math.round(r.similarity * 100)} %</div>` : null}</td>
              <td class="rd-text">${r.text_a}</td><td class="rd-text">${r.text_b}</td></tr>`)}</tbody></table>` : null}
      </div></div></div>`;
}
