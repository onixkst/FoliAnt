// Обработка событий сервера (SSE) → хранилище.
import { state, setState, patchTask, toast } from './store.js';
import { t } from './i18n.js';
import { appendFinding } from './search-api.js';

const ACTIVE = new Set(['queued', 'running', 'paused', 'cancelling']);
const LOG_CAP = 2000;

function addTo(map, id, entries, cap) {
  const cur = map[id] || [];
  const next = cur.concat(entries);
  return { ...map, [id]: next.length > cap ? next.slice(next.length - cap) : next };
}

export function mergeLog(id, entries) {
  const cur = state.logs[id] || [];
  const seen = new Set(cur.map((e) => e.id));
  const merged = cur.concat(entries.filter((e) => !seen.has(e.id))).sort((a, b) => a.id - b.id);
  setState({ logs: { ...state.logs, [id]: merged.slice(-LOG_CAP) } });
}

function onFinished(task) {
  const kinds = { done: 'success', failed: 'error', canceled: 'info', interrupted: 'warn' };
  const title = taskTitle(task);
  toast(kinds[task.state] || 'info', `toast.task.${task.state}`, { title });
  const s = state.settings;
  if (s['notify.system'] && 'Notification' in window && Notification.permission === 'granted' && document.hidden) {
    try { new Notification(title, { body: t(`toast.task.${task.state}`, { title }) }); } catch { /* нет прав */ }
  }
  if (s['notify.sound']) beep();
}

let audio = null;
function beep() {
  try {
    audio = audio || new (window.AudioContext || window.webkitAudioContext)();
    const o = audio.createOscillator(); const g = audio.createGain();
    o.connect(g); g.connect(audio.destination);
    o.frequency.value = 880; g.gain.value = 0.05;
    o.start(); o.stop(audio.currentTime + 0.18);
  } catch { /* звук недоступен */ }
}

// Заголовок «@ключ» — ключ i18n (так хранятся стандартные названия задач).
export function taskTitle(task) {
  return task.title.startsWith('@') ? t(task.title.slice(1)) : task.title;
}

export function handleEvent(type, d) {
  switch (type) {
    case 'snapshot': {
      const tasks = { ...state.tasks };
      for (const v of d.tasks) tasks[v.id] = v;
      setState({ tasks });
      break;
    }
    case 'settings.changed':
      setState({ settings: { ...state.settings, ...d.values } });
      break;
    case 'task.created':
      setState({ tasks: { ...state.tasks, [d.task.id]: d.task } });
      break;
    case 'task.state': {
      const prev = state.tasks[d.task.id];
      setState({ tasks: { ...state.tasks, [d.task.id]: d.task } });
      if (prev && ACTIVE.has(prev.state) && !ACTIVE.has(d.task.state)) onFinished(d.task);
      break;
    }
    case 'task.progress':
      patchTask(d.id, { progress: d.progress, eta: d.eta, counters: d.counters });
      break;
    case 'task.eta': patchTask(d.id, { eta: d.eta }); break;
    case 'task.stage': patchTask(d.id, { active_stage: d.active_stage }); break;
    case 'task.stages': patchTask(d.id, { stages: d.stages }); break;
    case 'task.current': patchTask(d.id, { current: d.text }); break;
    case 'task.metrics':
      if (state.tasks[d.id]) patchTask(d.id, { metrics: { ...state.tasks[d.id].metrics, ...d.metrics } });
      break;
    case 'task.warning':
      if (state.tasks[d.id]) patchTask(d.id, { warnings: [...state.tasks[d.id].warnings, d.warning] });
      break;
    case 'task.error_item':
      if (state.tasks[d.id]) patchTask(d.id, { errors: [...state.tasks[d.id].errors, d.error] });
      break;
    case 'task.log':
      setState({ logs: addTo(state.logs, d.id, [d.entry], LOG_CAP) });
      break;
    case 'task.item':
      setState({ items: addTo(state.items, d.id, [d.item], 500) });
      if (d.item && d.item.kind === 'finding') appendFinding(d.id, d.item);
      break;
    case 'task.stream': {
      const cur = d.reset ? '' : (state.streams[d.id] || '');
      setState({ streams: { ...state.streams, [d.id]: (cur + d.delta).slice(-4000) } });
      break;
    }
    case 'history.changed': {
      const next = { ...state.tasks };
      for (const id of d.deleted) delete next[id];
      setState({ tasks: next });
      break;
    }
    default: break;
  }
}
