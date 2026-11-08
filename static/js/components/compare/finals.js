// Итоговые ответы сторон рядом и выбор стороны, результат которой становится результатом задачи.
import { html } from '../../lib.js';
import { t } from '../../i18n.js';
import { post } from '../../api.js';
import { toast, reportError } from '../../store.js';
import { CopyButton } from '../common.js';

function FinalCard({ side, rep, canUse, onUse }) {
  const m = rep.metrics[side];
  const chosen = rep.used === side;
  return html`<section class=${`card cmp-final${chosen ? ' chosen' : ''}`}>
    <div class="final-head"><h3>${t('cmp.final_of', { side })} <span class="muted mono small-text">${m.model}</span></h3><span class="spacer"></span>
      ${chosen ? html`<span class="cap flag-ok">${t('cmp.chosen')}</span>` : null}</div>
    ${m.final_text ? html`<div class="final-text">${m.final_text}</div>` : html`<p class="muted">${t('cmp.no_final')}</p>`}
    <div class="row"><button type="button" class="btn small primary" disabled=${!canUse || !m.found} onClick=${() => onUse(side)}>${t('cmp.use', { side })}</button>
      ${m.final_text ? html`<${CopyButton} text=${() => m.final_text} />` : null}</div></section>`;
}

export function Finals({ id, rep, canUse, onUsed }) {
  const use = async (side) => {
    try { await post(`/search/${id}/compare/use`, { side }); toast('success', 'cmp.used', { side }); onUsed(); } catch (e) { reportError(e); }
  };
  return html`<div class="cmp-finals">${rep.labels.map((side) => html`<${FinalCard} key=${side} side=${side} rep=${rep} canUse=${canUse} onUse=${use} />`)}</div>`;
}
