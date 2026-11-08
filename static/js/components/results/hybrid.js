// Заметки про гибридный режим: сколько окон отобрано и проверка «сколько бы пропустил гибрид» для полного скана.
import { html } from '../../lib.js';
import { t } from '../../i18n.js';
import { Icon } from '../../icons.js';

export function HybridSelection({ stat }) {
  const h = stat && stat.hybrid;
  if (!h || !h.possible) return null;
  return html`<section class="card hybrid-note"><${Icon} name="info" size=${16} /> ${t('res.hybrid_selected', { selected: h.selected, possible: h.possible })} <span class="muted">${t('rag.hybrid_risk')}</span></section>`;
}

export function RecallReport({ recall, onClose }) {
  if (!recall) return null;
  const missed = recall.missed.length
    ? html`<details class="adv-details"><summary>${t('res.hybrid_missed', { n: recall.missed.length })}</summary>
        <ul>${recall.missed.map((m, i) => html`<li key=${i}><b>[${m.doc}${m.where ? `, ${m.where}` : ''}]</b> ${m.text}</li>`)}</ul></details>`
    : html`<p class="muted">${t('res.hybrid_none_missed')}</p>`;
  return html`<section class="card hybrid-note"><h3>${t('res.hybrid_recall_title')}</h3>
    <p>${t('res.hybrid_recall', { covered: recall.covered, total: recall.found_windows, pct: recall.recall_pct ?? 0, selected: recall.selected, possible: recall.possible, savings: recall.savings_pct })}</p>
    ${missed}
    <button type="button" class="btn small" onClick=${onClose}>${t('common.close')}</button></section>`;
}
