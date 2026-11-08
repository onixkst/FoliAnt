// Минимальное глобальное хранилище: иммутабельные обновления + хук подписки.
import { useState, useEffect, useRef } from './lib.js';

export const state = {
  sys: {},                 // /api/system/info
  settings: {},            // значения настроек
  schema: [],              // определения настроек
  tasks: {},               // id -> представление задачи
  logs: {},                // id -> [записи журнала]
  streams: {},             // id -> хвост потока ответа модели
  items: {},               // id -> [результаты шагов]
  scan: {},                // id задачи поиска -> результат (находки, итог, документы)
  toasts: [],
  ollama: { state: 'unknown' },
  connected: false,
  rev: 0,                  // растёт при смене языка: перерисовать всё
  help: null,              // id открытой справки
  picker: null,            // состояние выбора файлов
  docling: null,           // { status, spec, docs }
  modelsData: null,        // ответ /api/models
  gpu: null,               // ответ /api/gpu
  paramsSpec: null,        // /api/params/spec
  palette: false,          // открыта палитра быстрого перехода (Ctrl+K)
  exitDialog: false,       // открыт диалог выхода
  exited: null,            // null | 'quit' | 'background' — экран после выхода
  exitClosed: false,       // окно закрыто программой
  hotkeyCapture: null,     // действие, для которого записывается новая комбинация клавиш
  route: { page: 'search', arg: null },
};

const subs = new Set();

export function setState(patch) {
  Object.assign(state, typeof patch === 'function' ? patch(state) : patch);
  subs.forEach((f) => f());
}

export function useStore(selector) {
  const [, force] = useState(0);
  const sel = useRef(selector);
  sel.current = selector;
  const value = selector(state);
  const last = useRef(value);
  last.current = value;
  useEffect(() => {
    const listener = () => {
      const next = sel.current(state);
      if (!Object.is(next, last.current)) { last.current = next; force((n) => n + 1); }
    };
    subs.add(listener);
    listener();
    return () => subs.delete(listener);
  }, []);
  return value;
}

export function patchTask(id, patch) {
  const old = state.tasks[id];
  if (!old) return;
  setState({ tasks: { ...state.tasks, [id]: { ...old, ...patch } } });
}

let toastSeq = 0;
export function toast(kind, key, params, ttl = 6000) {
  const id = ++toastSeq;
  setState({ toasts: [...state.toasts, { id, kind, key, params }] });
  if (ttl) setTimeout(() => dismissToast(id), ttl);
  return id;
}
// Тост об ошибке команды: сообщение сервера (detail.message) или текст исключения.
export function reportError(e) {
  return toast('error', 'toast.command_failed', { reason: e.detail?.message || e.message });
}
export function dismissToast(id) {
  setState({ toasts: state.toasts.filter((t) => t.id !== id) });
}
