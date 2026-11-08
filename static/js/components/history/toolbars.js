// Панели истории: фильтры сверху и действия над выбранными запусками (удалить, очистить, сравнить, экспорт).
import { html, useState } from '../../lib.js';
import { t } from '../../i18n.js';
import { Icon } from '../../icons.js';

const STATES = ['', 'queued', 'running', 'paused', 'done', 'failed', 'canceled', 'interrupted'];
const KINDS = ['', 'search', 'docling', 'index.build'];
const PERIODS = ['', '7', '30'];
const CLEAR_OLDER_DAYS = 30;

function FilterSelect({ label, value, values, optionLabel, onChange }) {
  return html`<select class="input" aria-label=${label} value=${value} onChange=${(e) => onChange(e.target.value)}>
    ${values.map((v) => html`<option value=${v}>${optionLabel(v)}</option>`)}</select>`;
}

export function FilterBar({ filters, onChange }) {
  return html`<div class="toolbar">
    <input type="search" class="input" placeholder=${t('history.search')} aria-label=${t('history.search')} value=${filters.q} onInput=${(e) => onChange('q', e.target.value)} />
    <${FilterSelect} label=${t('history.filter_kind')} value=${filters.kind} values=${KINDS} onChange=${(v) => onChange('kind', v)}
      optionLabel=${(k) => (k ? t(`history.kind.${k}`) : t('history.all_kinds'))} />
    <${FilterSelect} label=${t('history.filter_state')} value=${filters.state} values=${STATES} onChange=${(v) => onChange('state', v)}
      optionLabel=${(s) => (s ? t(`state.${s}`) : t('history.all_states'))} />
    <${FilterSelect} label=${t('history.filter_period')} value=${filters.period} values=${PERIODS} onChange=${(v) => onChange('period', v)}
      optionLabel=${(d) => (d ? t('history.period_days', { n: d }) : t('history.all_time'))} />
  </div>`;
}

// Меню «Очистить»: по возрасту, только неудачные или всё.
function ClearMenu({ onRemove }) {
  const [open, setOpen] = useState(false);
  const run = async (...args) => { await onRemove(...args); setOpen(false); };
  return html`<div class="menu-wrap"><button type="button" class="btn small" aria-expanded=${open} onClick=${() => setOpen(!open)}>${t('history.clear')} <${Icon} name="down" size=${12} /></button>
    ${open ? html`<div class="menu" role="menu">
      <button type="button" role="menuitem" onClick=${() => run({ older_than_days: CLEAR_OLDER_DAYS }, 'history.confirm_older', { n: CLEAR_OLDER_DAYS })}>${t('history.clear_older', { n: CLEAR_OLDER_DAYS })}</button>
      <button type="button" role="menuitem" onClick=${() => run({ all: true, state: 'failed' }, 'history.confirm_failed')}>${t('history.clear_failed')}</button>
      <button type="button" role="menuitem" class="danger-text" onClick=${() => run({ all: true }, 'history.confirm_all')}>${t('history.clear_all')}</button></div>` : null}</div>`;
}

export function ActionBar({ selected, canCompare, onRemove, onCompare, onExport }) {
  const count = selected.length;
  return html`<div class="toolbar">
    <button type="button" class="btn small danger" disabled=${!count} onClick=${() => onRemove({ ids: selected }, 'history.confirm_selected', { n: count })}>
      <${Icon} name="trash" size=${14} /> ${t('history.delete_selected', { n: count })}</button>
    <${ClearMenu} onRemove=${onRemove} />
    <button type="button" class="btn small" disabled=${!canCompare} title=${t('history.compare_hint')} onClick=${onCompare}>${t('history.compare')}</button>
    <button type="button" class="btn small" onClick=${onExport}><${Icon} name="download" size=${14} /> ${count ? t('history.export_selected', { n: count }) : t('history.export_all')}</button>
    <span class="muted small-text">${t('history.clear_note')}</span>
  </div>`;
}
