import { html, useState, useEffect } from '../lib.js';
import { useStore, setState, state } from '../store.js';
import { t } from '../i18n.js';
import { get, post } from '../api.js';
import { formatDuration, formatDateTime, percent } from '../format.js';
import { PageHeader } from '../components/common.js';
import { StateBadge } from '../components/taskcard.js';
import { taskTitle } from '../events.js';
import { toast } from '../store.js';

const STATES = ['', 'queued', 'running', 'paused', 'done', 'failed', 'canceled', 'interrupted'];
const PAGE = 50;

export function HistoryPage() {
  const tasks = useStore((s) => s.tasks);
  useStore((s) => s.rev);
  const [filter, setFilter] = useState('');
  const [q, setQ] = useState('');
  const [more, setMore] = useState(true);

  const loadMore = async (reset) => {
    const offset = reset ? 0 : Object.keys(state.tasks).length;
    const r = await get(`/tasks?limit=${PAGE}&offset=${offset}`);
    const next = { ...(reset ? state.tasks : state.tasks) };
    for (const v of r.tasks) next[v.id] = { ...(next[v.id] || {}), ...v };
    setState({ tasks: next });
    setMore(r.tasks.length === PAGE);
  };
  useEffect(() => { loadMore(true).catch(() => {}); }, []);

  const rows = Object.values(tasks)
    .filter((x) => (!filter || x.state === filter) && (!q || taskTitle(x).toLowerCase().includes(q.toLowerCase()) || x.kind.includes(q)))
    .sort((a, b) => b.created - a.created);

  const act = async (id, action) => {
    try { await post(`/tasks/${id}/${action}`); } catch (e) { toast('error', 'toast.command_failed', { reason: e.message }); }
  };

  return html`<${PageHeader} title=${t('nav.history')} />
    <div class="card">
      <div class="toolbar">
        <input type="search" class="input" placeholder=${t('history.search')} aria-label=${t('history.search')} value=${q}
               onInput=${(e) => setQ(e.target.value)} />
        <select class="input" aria-label=${t('history.filter_state')} value=${filter} onChange=${(e) => setFilter(e.target.value)}>
          ${STATES.map((s) => html`<option value=${s}>${s ? t(`state.${s}`) : t('history.all_states')}</option>`)}
        </select>
      </div>
      ${rows.length === 0 ? html`<p class="muted pad">${t('history.empty')}</p>` : html`
      <div class="table-wrap"><table class="table">
        <thead><tr><th>${t('history.col.task')}</th><th>${t('history.col.state')}</th><th>${t('history.col.started')}</th>
          <th>${t('history.col.duration')}</th><th>${t('history.col.progress')}</th><th></th></tr></thead>
        <tbody>${rows.map((x) => html`<tr key=${x.id}>
          <td><a href=${`#/task/${x.id}`}>${taskTitle(x)}</a><div class="muted small-text">${x.kind}</div></td>
          <td><${StateBadge} task=${x} /></td>
          <td>${formatDateTime(x.started || x.created)}</td>
          <td>${formatDuration(x.eta?.elapsed)}</td>
          <td>${percent(x.progress) === null ? '—' : `${Math.round(percent(x.progress))} %`}</td>
          <td class="row-actions">
            ${x.state === 'interrupted' && x.resumable ? html`<button type="button" class="btn small" onClick=${() => act(x.id, 'continue')}>${t('task.continue')}</button>` : null}
            ${['done', 'failed', 'canceled', 'interrupted'].includes(x.state) ? html`<button type="button" class="btn small" onClick=${() => act(x.id, 'retry')}>${t('task.retry')}</button>` : null}
          </td></tr>`)}</tbody></table></div>`}
      ${more ? html`<div class="pad"><button type="button" class="btn" onClick=${() => loadMore(false)}>${t('history.load_more')}</button></div>` : null}
    </div>`;
}
