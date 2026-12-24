// Состояние страницы сравнения: отчёт с сервера (обновляется, пока задача идёт), фильтр по классу окон и просмотрщик источника.
import { useEffect, useMemo, useState } from './lib.js';
import { get } from './api.js';
import { ACTIVE_STATES } from './results-state.js';

const POLL_MS = 4000;

export function useCompareReport(id, task) {
  const [rep, setRep] = useState(null);
  const [filter, setFilter] = useState('all');
  const reload = () => get(`/search/${id}/compare`).then(setRep).catch(() => {});
  const stateKey = task ? `${task.state}:${task.finished || ''}` : '';
  const running = Boolean(task) && ACTIVE_STATES.includes(task.state);
  useEffect(() => { reload(); }, [id, stateKey]);
  useEffect(() => {
    if (!running) return undefined;
    const timer = setInterval(reload, POLL_MS);
    return () => clearInterval(timer);
  }, [id, running]);
  const windows = useMemo(() => (rep ? rep.windows.filter((w) => filter === 'all' || w.cls === filter) : []), [rep, filter]);
  return { rep, windows, filter, setFilter, reload, running };
}
