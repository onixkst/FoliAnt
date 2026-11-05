// История запусков: фильтры, повтор с теми же настройками, продолжение, экспорт, очистка.
import { html, useState, useEffect, useMemo } from '../lib.js';
import { useStore, setState, state, toast } from '../store.js';
import { t } from '../i18n.js';
import { get, post } from '../api.js';
import { Icon } from '../icons.js';
import { formatDuration, formatDateTime } from '../format.js';
import { PageHeader, HelpButton } from '../components/common.js';
import { StateBadge } from '../components/taskcard.js';
import { taskTitle } from '../events.js';
import { RunDiff } from '../components/rundiff.js';

const STATES = ['', 'queued', 'running', 'paused', 'done', 'failed', 'canceled', 'interrupted'];
const KINDS = ['', 'search', 'docling', 'index.build'];
const PERIODS = [['', 0], ['7', 7], ['30', 30]];
const PAGE = 50;
const FINAL = ['done', 'failed', 'canceled', 'interrupted'];

const kindOf = (x) => (x.kind.startsWith('search.') ? 'search' : x.kind.startsWith('docling.') ? 'docling' : x.kind);

function modeLabel(x) {
  const m = x.params && x.params.mode;
  if (x.kind === 'search.compare') return t('history.mode.compare');
  return m ? t(`search.mode.${m}`) : '';
}

function modelLabel(x) {
  const p = x.params || {};
  if (x.kind === 'search.compare') return `${p.llm} · ${p.llm_b}`;
  if (x.kind === 'index.build') return p.embed_model || '';
  if (x.kind === 'search.words') return '';
  return p.llm || '';
}

function resultLabel(x) {
  const c = x.counters || {};
  if (x.kind.startsWith('docling.')) return c.files ? t('history.res.files', { n: c.files }) : '';
  if (x.kind === 'index.build') return c.docs ? t('history.res.docs', { n: c.docs }) : '';
  if (x.kind === 'search.compare') return c.found_A !== undefined ? `A ${c.found_A} · B ${c.found_B}` : '';
  return c.found !== undefined ? t('history.res.found', { n: c.found }) : '';
}

function target(x) {
  const p = x.params || {};
  if (x.kind.startsWith('docling.')) {
    const f = (p.items || [])[0];
    return f ? `${(p.items || []).length} · ${String(f.root || f.path || '').split(/[\\/]/).filter(Boolean).pop() || ''}` : '';
  }
  const first = (p.targets || [])[0];
  return first ? String(first).split(/[\\/]/).filter(Boolean).pop() + ((p.targets || []).length > 1 ? ` (+${p.targets.length - 1})` : '') : '';
}

export function HistoryPage() {
  const tasks = useStore((s) => s.tasks);
  useStore((s) => s.rev);
  const [filter, setFilter] = useState('');
  const [kind, setKind] = useState('');
  const [period, setPeriod] = useState('');
  const [q, setQ] = useState('');
  const [more, setMore] = useState(true);
  const [sel, setSel] = useState(new Set());
  const [menu, setMenu] = useState(false);
  const [diff, setDiff] = useState(null);

  const loadMore = async (reset) => {
    const offset = reset ? 0 : Object.keys(state.tasks).length;
    const days = Number(period) || 0;
    const qs = new URLSearchParams({ limit: String(PAGE), offset: String(offset) });
    if (filter) qs.set('state', filter);
    if (kind) qs.set('kind', kind);
    if (q) qs.set('q', q);
    if (days) qs.set('since', String(Date.now() / 1000 - days * 86400));
    const r = await get(`/tasks?${qs}`);
    const next = { ...state.tasks };
    for (const v of r.tasks) next[v.id] = { ...(next[v.id] || {}), ...v };
    setState({ tasks: next });
    setMore(r.tasks.length === PAGE);
  };
  useEffect(() => { const timer = setTimeout(() => loadMore(true).catch(() => {}), q ? 300 : 0); return () => clearTimeout(timer); }, [filter, kind, period, q]);

  const rows = useMemo(() => {
    const days = Number(period) || 0;
    const since = days ? Date.now() / 1000 - days * 86400 : 0;
    const needle = q.toLowerCase();
    return Object.values(tasks)
      .filter((x) => (!filter || x.state === filter) && (!kind || kindOf(x) === kind || x.kind === kind) && x.created >= since
        && (!needle || taskTitle(x).toLowerCase().includes(needle) || x.kind.includes(needle) || JSON.stringify(x.params || {}).toLowerCase().includes(needle)))
      .sort((a, b) => b.created - a.created);
  }, [tasks, filter, kind, period, q]);

  const act = async (id, action) => {
    try { await post(`/tasks/${id}/${action}`); } catch (e) { toast('error', 'toast.command_failed', { reason: e.message }); }
  };
  const reopen = async (x) => {
    try {
      const r = await post(`/history/${x.id}/reopen`);
      if (r.page === 'search') setState({ searchDraft: { ...(state.searchDraft || {}), question: r.form.question || '', compare: Boolean(r.form.compare),
        reopened: { id: x.id, title: taskTitle(x), state: r.state, resumable: r.resumable } } });
      if (r.skipped.length) toast('warn', 'history.reopen_skipped', { n: r.skipped.length });
      location.hash = `#/${r.page === 'history' ? 'history' : r.page}`;
    } catch (e) { toast('error', 'toast.command_failed', { reason: e.detail?.message || e.message }); }
  };
  const remove = async (body, confirmKey, params) => {
    if (!window.confirm(t(confirmKey, params))) return;
    try {
      const r = await post('/history/delete', body);
      toast('success', 'history.deleted', { n: r.deleted.length });
      if (r.skipped.length) toast('warn', 'history.skipped_active', { n: r.skipped.length });
      setSel(new Set());
      await loadMore(true);
    } catch (e) { toast('error', 'toast.command_failed', { reason: e.detail?.message || e.message }); }
    setMenu(false);
  };
  const toggle = (id) => { const n = new Set(sel); if (n.has(id)) n.delete(id); else n.add(id); setSel(n); };
  const finals = rows.filter((x) => FINAL.includes(x.state));
  const comparable = (id) => { const x = tasks[id]; return x && x.kind.startsWith('search.') && x.kind !== 'search.compare'; };
  const picked = [...sel];
  const exportRuns = async (all) => {
    try {
      const r = await post('/history/export', all ? { all: true } : { ids: picked });
      toast('success', 'history.exported', { name: r.name, n: r.runs });
    } catch (e) { toast('error', 'toast.command_failed', { reason: e.detail?.message || e.message }); }
  };

  return html`<${PageHeader} title=${t('nav.history')}><${HelpButton} id="history" /></${PageHeader}>
    <div class="card">
      <div class="toolbar">
        <input type="search" class="input" placeholder=${t('history.search')} aria-label=${t('history.search')} value=${q} onInput=${(e) => setQ(e.target.value)} />
        <select class="input" aria-label=${t('history.filter_kind')} value=${kind} onChange=${(e) => setKind(e.target.value)}>
          ${KINDS.map((k) => html`<option value=${k}>${k ? t(`history.kind.${k}`) : t('history.all_kinds')}</option>`)}</select>
        <select class="input" aria-label=${t('history.filter_state')} value=${filter} onChange=${(e) => setFilter(e.target.value)}>
          ${STATES.map((s) => html`<option value=${s}>${s ? t(`state.${s}`) : t('history.all_states')}</option>`)}</select>
        <select class="input" aria-label=${t('history.filter_period')} value=${period} onChange=${(e) => setPeriod(e.target.value)}>
          ${PERIODS.map(([v]) => html`<option value=${v}>${v ? t('history.period_days', { n: v }) : t('history.all_time')}</option>`)}</select>
      </div>
      <div class="toolbar">
        <button type="button" class="btn small danger" disabled=${!sel.size} onClick=${() => remove({ ids: [...sel] }, 'history.confirm_selected', { n: sel.size })}>
          <${Icon} name="trash" size=${14} /> ${t('history.delete_selected', { n: sel.size })}</button>
        <div class="menu-wrap"><button type="button" class="btn small" aria-expanded=${menu} onClick=${() => setMenu(!menu)}>${t('history.clear')} <${Icon} name="down" size=${12} /></button>
          ${menu ? html`<div class="menu" role="menu">
            <button type="button" role="menuitem" onClick=${() => remove({ older_than_days: 30 }, 'history.confirm_older', { n: 30 })}>${t('history.clear_older', { n: 30 })}</button>
            <button type="button" role="menuitem" onClick=${() => remove({ all: true, state: 'failed' }, 'history.confirm_failed')}>${t('history.clear_failed')}</button>
            <button type="button" role="menuitem" class="danger-text" onClick=${() => remove({ all: true }, 'history.confirm_all')}>${t('history.clear_all')}</button></div>` : null}</div>
        <button type="button" class="btn small" disabled=${picked.length !== 2 || !picked.every(comparable)} title=${t('history.compare_hint')}
          onClick=${() => setDiff(picked)}>${t('history.compare')}</button>
        <button type="button" class="btn small" onClick=${() => exportRuns(!sel.size)}><${Icon} name="download" size=${14} /> ${sel.size ? t('history.export_selected', { n: sel.size }) : t('history.export_all')}</button>
        <span class="muted small-text">${t('history.clear_note')}</span>
      </div>
      ${rows.length === 0 ? html`<p class="muted pad">${t('history.empty')}</p>` : html`
      <div class="table-wrap"><table class="table history-table">
        <thead><tr><th><input type="checkbox" aria-label=${t('res.select_all')} checked=${finals.length > 0 && finals.every((x) => sel.has(x.id))}
            onChange=${(e) => setSel(e.target.checked ? new Set(finals.map((x) => x.id)) : new Set())} /></th>
          <th>${t('history.col.started')}</th><th>${t('history.col.task')}</th><th>${t('history.col.mode')}</th><th>${t('history.col.model')}</th>
          <th>${t('history.col.duration')}</th><th>${t('history.col.result')}</th><th>${t('history.col.state')}</th><th></th></tr></thead>
        <tbody>${rows.map((x) => html`<tr key=${x.id}>
          <td><input type="checkbox" disabled=${!FINAL.includes(x.state)} checked=${sel.has(x.id)} aria-label=${t('res.select_row')} onChange=${() => toggle(x.id)} /></td>
          <td class="nowrap">${formatDateTime(x.started || x.created)}</td>
          <td><a href=${`#/task/${x.id}`}>${taskTitle(x)}</a><div class="muted small-text">${t(`history.kind.${kindOf(x)}`)} · ${target(x)}</div></td>
          <td>${modeLabel(x)}</td><td class="muted small-text">${modelLabel(x)}</td>
          <td class="nowrap">${formatDuration(x.eta?.elapsed)}</td><td>${resultLabel(x)}</td>
          <td><${StateBadge} task=${x} /></td>
          <td class="row-actions">
            ${x.state === 'interrupted' && x.resumable ? html`<button type="button" class="btn small primary" onClick=${() => act(x.id, 'continue')}>${t('task.continue')}</button>` : null}
            ${FINAL.includes(x.state) ? html`<button type="button" class="btn small" title=${t('history.repeat_hint')} onClick=${() => reopen(x)}>${t('task.retry')}</button>` : null}
          </td></tr>`)}</tbody></table></div>`}
      ${diff ? html`<${RunDiff} a=${diff[0]} b=${diff[1]} onClose=${() => setDiff(null)} />` : null}
      ${more ? html`<div class="pad"><button type="button" class="btn" onClick=${() => loadMore(false)}>${t('history.load_more')}</button></div>` : null}
    </div>`;
}
