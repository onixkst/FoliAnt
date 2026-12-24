// Прогресс активной задачи на значке в панели задач (только окно pywebview: у него есть мост к Python).
import { useEffect } from '../lib.js';
import { useStore } from '../store.js';
import { percent } from '../format.js';

const bridge = () => window.pywebview && window.pywebview.api && window.pywebview.api.set_progress;

export function TaskbarProgress() {
  const tasks = useStore((s) => s.tasks);
  const running = Object.values(tasks).filter((x) => ['running', 'paused', 'pausing'].includes(x.state)).sort((a, b) => a.created - b.created);
  const cur = running.find((x) => x.state === 'running') || running[0];
  const pct = cur ? percent(cur.progress) : null;
  const state = !cur ? 'none' : cur.state === 'paused' ? 'paused' : pct === null ? 'indeterminate' : 'normal';
  const rounded = pct === null ? 0 : Math.round(pct);
  useEffect(() => {
    const send = bridge();
    if (send) send(state, rounded).catch(() => {});
  }, [state, rounded]);
  return null;
}
