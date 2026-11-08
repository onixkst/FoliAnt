// Сравнение моделей: таблица метрик по сторонам, согласие по окнам и «турнирная таблица» пар.
import { html } from '../../lib.js';
import { t } from '../../i18n.js';
import { formatDuration } from '../../format.js';

const MARK = { ok: '✔', near: '◐', bad: '✖' };

export const val = (v, fmt) => (v === null || v === undefined ? '—' : fmt ? fmt(v) : v);

const METRIC_ROWS = [
  ['windows', (m) => m.windows],
  ['found', (m) => m.found],
  ['seconds', (m) => val(m.seconds, formatDuration)],
  ['sec_per_window', (m) => val(m.sec_per_window, (x) => `${x} ${t('time.s')}`)],
  ['tokens_per_s', (m) => val(m.tokens_per_s)],
  ['final_seconds', (m) => val(m.final_seconds, formatDuration)],
  ['verified_pct', (m) => val(m.verified_pct, (x) => `${x} %`)],
  ['quotes', (m) => `${MARK.ok} ${m.quotes.ok}  ${MARK.near} ${m.quotes.near}  ${MARK.bad} ${m.quotes.bad}`],
  ['truncated', (m) => m.truncated],
  ['errors', (m) => m.errors],
];

export function Metrics({ rep }) {
  const { labels } = rep;
  // параметры стороны, отличающиеся от основных, показываются под названием модели
  const extras = (label) => Object.entries(rep.sides.find((s) => s.label === label)?.params || {}).map(([k, v]) => `${k}=${v}`).join(', ');
  return html`<table class="table cmp-metrics"><thead><tr><th>${t('cmp.metric')}</th>${labels.map((lb) => html`<th key=${lb}>${lb} · <span class="mono">${rep.metrics[lb].model}</span>
      ${extras(lb) ? html`<div class="muted small-text mono">${extras(lb)}</div>` : null}</th>`)}</tr></thead>
    <tbody>${METRIC_ROWS.map(([key, cell]) => html`<tr key=${key}><td>${t(`cmp.m.${key}`)}</td>${labels.map((lb) => html`<td key=${lb}>${cell(rep.metrics[lb])}</td>`)}</tr>`)}</tbody></table>`;
}

const classLabel = (c) => t(`cmp.cls.${c}`);

export function Agreement({ ag, classes }) {
  const total = Math.max(1, ag.total);
  const segment = (c) => (ag[c] ? html`<span class=${`seg-${c}`} ref=${(el) => el && el.style.setProperty('--w', `${(100 * ag[c]) / total}%`)} title=${`${classLabel(c)}: ${ag[c]}`}></span>` : null);
  const similarity = ag.avg_similarity !== null ? ` · ${t('cmp.similarity', { pct: Math.round(ag.avg_similarity * 100) })}` : '';
  return html`<div class="cmp-agree">
    <div class="cmp-bar" role="img" aria-label=${t('cmp.agreement')}>${classes.map(segment)}</div>
    <ul class="cmp-legend">${classes.map((c) => html`<li key=${c}><span class=${`swatch sw-${c}`}></span> ${classLabel(c)}: <b>${ag[c]}</b></li>`)}</ul>
    <p class="muted">${t('cmp.disagree', { pct: ag.disagree_pct })}${similarity}</p></div>`;
}

// Как часто пары сторон согласны между собой (нужны три стороны и больше).
export function Pairs({ rep }) {
  if (rep.labels.length < 3) return null;
  return html`<table class="table cmp-pairs"><thead><tr><th>${t('cmp.pair')}</th><th>${t('cmp.pair_agree')}</th><th>${t('cmp.pair_similarity')}</th></tr></thead>
    <tbody>${rep.pairs.map((p) => html`<tr key=${`${p.a}${p.b}`}><td>${p.a} — ${p.b}</td><td>${val(p.agree_pct, (x) => `${x} %`)}</td>
      <td>${val(p.avg_similarity, (x) => `${Math.round(x * 100)} %`)}</td></tr>`)}</tbody></table>`;
}
