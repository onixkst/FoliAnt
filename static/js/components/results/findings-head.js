// Шапка списка находок: счётчики, статистика цитат, действия над результатом, вид и фильтры.
import { html } from '../../lib.js';
import { t } from '../../i18n.js';
import { Segmented, Switch, HelpButton } from '../common.js';
import { saveSetting } from '../../models-api.js';
import { expandToFullScan } from '../../search-api.js';

const VIEWS = ['feed', 'table', 'linked'];
const EXPANDABLE_MODES = ['rag', 'hybrid', 'words'];

function citeTotals(findings) {
  return findings.reduce((a, f) => ({ ok: a.ok + f.q_ok, near: a.near + f.q_near, bad: a.bad + f.q_bad }), { ok: 0, near: 0, bad: 0 });
}

export function FindingsHeader({ id, task, res, shown, view, running, qstats, recallBusy, onCheckHybrid }) {
  const mode = task.params?.mode || 'scan';
  const totals = citeTotals(res.findings);
  const count = shown !== res.findings.length ? `${shown} / ${res.findings.length}` : shown;
  const viewOptions = VIEWS.map((v) => ({ value: v, label: t(`res.view.${v}`) }));
  return html`<div class="res-head"><h2>${t('res.findings')} <span class="muted">(${count})</span></h2>
    ${totals.ok + totals.near + totals.bad ? html`<span class="muted">${t('res.cites_total', totals)}</span>` : null}
    ${qstats.length ? html`<span class="muted small-text" title=${t('res.false_flags_hint')}>${qstats.map((m) => t('res.false_flags', { model: m.model, n: m.false_flags, total: m.flagged, pct: m.false_pct })).join(' · ')}</span>` : null}
    <span class="spacer"></span>
    ${mode === 'scan' && !running && res.findings.length ? html`<button type="button" class="btn small" disabled=${recallBusy}
      title=${t('res.hybrid_check_hint')} onClick=${onCheckHybrid}>${t('res.hybrid_check')}</button>` : null}
    ${EXPANDABLE_MODES.includes(task.params?.mode) && !running ? html`<button type="button" class="btn small" onClick=${() => expandToFullScan(id)}
      title=${t('res.expand_full_hint')}>${t('res.expand_full')}</button>` : null}
    <${Segmented} value=${view} ariaLabel=${t('res.view')} onChange=${(v) => saveSetting('ui.results_view', v)} options=${viewOptions} />
    <${HelpButton} id="results_view" /></div>`;
}

export function FindingsFilter({ filter, docs, onChange }) {
  const set = (patch) => onChange({ ...filter, ...patch });
  return html`<div class="toolbar">
    <input type="search" class="input" placeholder=${t('res.search')} aria-label=${t('res.search')} value=${filter.q} onInput=${(e) => set({ q: e.target.value })} />
    <select class="input" aria-label=${t('res.col.doc')} value=${filter.doc} onChange=${(e) => set({ doc: e.target.value })}>
      <option value="">${t('res.all_docs')}</option>${docs.map((d) => html`<option value=${d}>${d}</option>`)}</select>
    <${Switch} checked=${filter.hideBad} onChange=${(v) => set({ hideBad: v })} label=${t('res.hide_unverified')} />
  </div>`;
}
