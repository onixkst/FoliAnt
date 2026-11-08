// Данные и действия раздела «История»: фильтры, загрузка страниц, повтор, удаление, экспорт.
import { useEffect, useMemo, useState } from './lib.js';
import { useStore, setState, state, toast, reportError } from './store.js';
import { t } from './i18n.js';
import { get, post } from './api.js';
import { taskTitle } from './events.js';
import { kindOf } from './components/history/labels.js';

export const PAGE_SIZE = 50;
export const FINAL_STATES = ['done', 'failed', 'canceled', 'interrupted'];
const DAY_S = 86400;
const sinceFor = (period) => (Number(period) ? Date.now() / 1000 - Number(period) * DAY_S : 0);

// Фильтры списка и сами строки: сервер отдаёт страницами, а совпадение с фильтрами дополнительно проверяется на клиенте
// (задачи в общем хранилище приходят и по SSE).
export function useHistoryList() {
  const tasks = useStore((s) => s.tasks);
  const [filters, setFilters] = useState({ state: '', kind: '', period: '', q: '' });
  const [more, setMore] = useState(true);
  const setFilter = (key, value) => setFilters((f) => ({ ...f, [key]: value }));

  const load = async (reset) => {
    const qs = new URLSearchParams({ limit: String(PAGE_SIZE), offset: String(reset ? 0 : Object.keys(state.tasks).length) });
    if (filters.state) qs.set('state', filters.state);
    if (filters.kind) qs.set('kind', filters.kind);
    if (filters.q) qs.set('q', filters.q);
    if (sinceFor(filters.period)) qs.set('since', String(sinceFor(filters.period)));
    const r = await get(`/tasks?${qs}`);
    const next = { ...state.tasks };
    for (const v of r.tasks) next[v.id] = { ...(next[v.id] || {}), ...v };
    setState({ tasks: next });
    setMore(r.tasks.length === PAGE_SIZE);
  };
  useEffect(() => {
    const timer = setTimeout(() => load(true).catch(() => {}), filters.q ? 300 : 0);
    return () => clearTimeout(timer);
  }, [filters.state, filters.kind, filters.period, filters.q]);

  const rows = useMemo(() => {
    const since = sinceFor(filters.period);
    const needle = filters.q.toLowerCase();
    const matchesText = (x) => !needle || taskTitle(x).toLowerCase().includes(needle) || x.kind.includes(needle)
      || JSON.stringify(x.params || {}).toLowerCase().includes(needle);
    return Object.values(tasks)
      .filter((x) => (!filters.state || x.state === filters.state) && (!filters.kind || kindOf(x) === filters.kind || x.kind === filters.kind)
        && x.created >= since && matchesText(x))
      .sort((a, b) => b.created - a.created);
  }, [tasks, filters]);

  return { filters, setFilter, rows, more, loadMore: () => load(false), reload: () => load(true), tasks };
}

export const continueRun = (id) => post(`/tasks/${id}/continue`).catch(reportError);

// «Повторить»: открыть нужный раздел с теми же настройками и вопросом.
export async function reopenRun(x) {
  try {
    const r = await post(`/history/${x.id}/reopen`);
    if (r.page === 'search') {
      setState({ searchDraft: { ...(state.searchDraft || {}), question: r.form.question || '', compare: Boolean(r.form.compare),
        reopened: { id: x.id, title: taskTitle(x), state: r.state, resumable: r.resumable } } });
    }
    if (r.skipped.length) toast('warn', 'history.reopen_skipped', { n: r.skipped.length });
    location.hash = `#/${r.page}`;
  } catch (e) { reportError(e); }
}

// Удаление после подтверждения; true — что-то удалено.
export async function deleteRuns(body, confirmKey, params) {
  if (!window.confirm(t(confirmKey, params))) return false;
  try {
    const r = await post('/history/delete', body);
    toast('success', 'history.deleted', { n: r.deleted.length });
    if (r.skipped.length) toast('warn', 'history.skipped_active', { n: r.skipped.length });
    return true;
  } catch (e) { reportError(e); return false; }
}

export async function exportRuns(ids) {
  try {
    const r = await post('/history/export', ids ? { ids } : { all: true });
    toast('success', 'history.exported', { name: r.name, n: r.runs });
  } catch (e) { reportError(e); }
}
