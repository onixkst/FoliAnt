// Значки находки: откуда она (RAG/слова/гибрид) и сколько цитат подтверждено.
import { html } from '../../lib.js';
import { t } from '../../i18n.js';

export const MARK = { ok: '✔', near: '◐', bad: '✖' };

export function SourceBadges({ f }) {
  if (!f.src) return null;
  return html`<span class="src-badges"><span class=${`cap src-${f.src}`} title=${t(`res.src.${f.src}.desc`)}>${t(`res.src.${f.src}`)}</span>
    ${f.score != null ? html`<span class="muted small-text" title=${t('res.score')}>${t('res.score_value', { v: f.score.toFixed(2) })}</span>` : null}</span>`;
}

const CITE_KINDS = [['ok', 'q_ok'], ['near', 'q_near'], ['bad', 'q_bad']];

export function CiteBadges({ f }) {
  if (f.src) return null;
  const shown = CITE_KINDS.filter(([, field]) => f[field]);
  if (!shown.length) return html`<span class="muted small-text">${t('res.no_quotes')}</span>`;
  return html`<span class="cites">${shown.map(([kind, field]) => html`<span class=${`cite ${kind}`} title=${t(`res.cite.${kind}`)}>${MARK[kind]} ${f[field]}</span>`)}</span>`;
}
