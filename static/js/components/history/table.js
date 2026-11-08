// Таблица запусков с выбором строк и кнопками «Продолжить» / «Повторить».
import { html } from '../../lib.js';
import { t } from '../../i18n.js';
import { formatDuration, formatDateTime } from '../../format.js';
import { StateBadge } from '../taskcard.js';
import { taskTitle } from '../../events.js';
import { FINAL_STATES, continueRun, reopenRun } from '../../history-api.js';
import { kindOf, modeLabel, modelLabel, resultLabel, targetLabel } from './labels.js';

const isFinal = (x) => FINAL_STATES.includes(x.state);

function RunRow({ x, checked, onToggle }) {
  return html`<tr>
    <td><input type="checkbox" disabled=${!isFinal(x)} checked=${checked} aria-label=${t('res.select_row')} onChange=${() => onToggle(x.id)} /></td>
    <td class="nowrap">${formatDateTime(x.started || x.created)}</td>
    <td><a href=${`#/task/${x.id}`}>${taskTitle(x)}</a><div class="muted small-text">${t(`history.kind.${kindOf(x)}`)} · ${targetLabel(x)}</div></td>
    <td>${modeLabel(x)}</td><td class="muted small-text">${modelLabel(x)}</td>
    <td class="nowrap">${formatDuration(x.eta?.elapsed)}</td><td>${resultLabel(x)}</td>
    <td><${StateBadge} task=${x} /></td>
    <td class="row-actions">
      ${x.state === 'interrupted' && x.resumable ? html`<button type="button" class="btn small primary" onClick=${() => continueRun(x.id)}>${t('task.continue')}</button>` : null}
      ${isFinal(x) ? html`<button type="button" class="btn small" title=${t('history.repeat_hint')} onClick=${() => reopenRun(x)}>${t('task.retry')}</button>` : null}
    </td></tr>`;
}

const COLUMNS = ['started', 'task', 'mode', 'model', 'duration', 'result', 'state'];

export function HistoryTable({ rows, selected, onToggle, onSelectAll }) {
  const finals = rows.filter(isFinal);
  const allChecked = finals.length > 0 && finals.every((x) => selected.has(x.id));
  return html`<div class="table-wrap"><table class="table history-table">
    <thead><tr><th><input type="checkbox" aria-label=${t('res.select_all')} checked=${allChecked} onChange=${(e) => onSelectAll(e.target.checked ? finals.map((x) => x.id) : [])} /></th>
      ${COLUMNS.map((c) => html`<th>${t(`history.col.${c}`)}</th>`)}<th></th></tr></thead>
    <tbody>${rows.map((x) => html`<${RunRow} key=${x.id} x=${x} checked=${selected.has(x.id)} onToggle=${onToggle} />`)}</tbody></table></div>`;
}
