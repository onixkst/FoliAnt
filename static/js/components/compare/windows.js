// Окна сравнения: для каждого окна ответы всех сторон колонками, класс согласия и сходство.
import { html, useState } from '../../lib.js';
import { t } from '../../i18n.js';

const MARK = { ok: '✔', near: '◐', bad: '✖' };
const CLAMP_FROM = 500;

function sideStatus(d) {
  if (d.status === 'error') return html`<span class="err-text">${t('cmp.status.error')}</span>`;
  return t(`cmp.status.${d.found === false ? 'none' : d.status}`);
}

// Ответ одной стороны на окно: статус, время, усечение, цитаты и текст.
function SideAnswer({ d, expanded }) {
  if (!d) return html`<span class="muted">—</span>`;
  const cites = d.q_ok + d.q_near + d.q_bad;
  const clamp = d.text && d.text.length > CLAMP_FROM && !expanded;
  return html`<div class="cmp-side">
    <div class="small-text muted">${sideStatus(d)}
      · ${d.seconds ? `${d.seconds.toFixed(1)} ${t('time.s')}` : ''}${d.truncated ? html` · <span class="err-text">${t('cmp.truncated')}</span>` : null}
      ${cites ? html` · ${MARK.ok}${d.q_ok} ${MARK.near}${d.q_near} ${MARK.bad}${d.q_bad}` : null}</div>
    <div class=${`finding-text${clamp ? ' clamp' : ''}`}>${d.text || (d.error ? d.error : '—')}</div></div>`;
}

export function WindowRow({ w, open, labels }) {
  const [expanded, setExpanded] = useState(false);
  const answer = (lb) => (w[lb] ? { ...w[lb], found: w[lb].text !== '' } : w[lb]);
  return html`<article class=${`cmp-window cls-${w.cls}`}>
    <header class="finding-head">
      <button type="button" class="ref-link" disabled=${!w.md_path} onClick=${() => open(w)}>[${w.doc}${w.where ? `, ${w.where}` : ''}]</button>
      <span class=${`cap cmp-cls-${w.cls}`}>${t(`cmp.cls.${w.cls}`)}</span>
      ${w.similarity !== null ? html`<span class="muted small-text">${t('cmp.sim_value', { pct: Math.round(w.similarity * 100) })}</span>` : null}
      <span class="spacer"></span><button type="button" class="btn small linklike" onClick=${() => setExpanded(!expanded)}>${expanded ? t('res.collapse') : t('res.expand')}</button></header>
    <div class="cmp-cols" ref=${(el) => el && el.style.setProperty('--n', String(labels.length))}>${labels.map((lb) => html`<div key=${lb}><h4>${lb}</h4><${SideAnswer} d=${answer(lb)} expanded=${expanded} /></div>`)}</div>
  </article>`;
}
