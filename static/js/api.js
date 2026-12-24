// Обёртка над fetch и SSE-клиент.
export class ApiError extends Error {
  constructor(status, detail) {
    super(detail?.message || detail?.code || `HTTP ${status}`);
    this.status = status;
    this.code = detail?.code || 'http_error';
    this.detail = detail || {};
  }
}

export async function api(method, path, body) {
  const init = { method, headers: {} };
  if (body !== undefined) {
    init.headers['Content-Type'] = 'application/json';
    init.body = JSON.stringify(body);
  }
  const r = await fetch(`/api${path}`, init);
  if (!r.ok) {
    let detail = null;
    try { detail = (await r.json()).detail; } catch { /* тело не JSON */ }
    throw new ApiError(r.status, detail);
  }
  return r.status === 204 ? null : r.json();
}
export const get = (p) => api('GET', p);
export const post = (p, b) => api('POST', p, b ?? {});
export const put = (p, b) => api('PUT', p, b);
export const del = (p) => api('DELETE', p);

const EVENT_TYPES = ['snapshot', 'settings.changed', 'task.created', 'task.state', 'task.progress', 'task.eta',
  'task.log', 'task.item', 'task.warning', 'task.metrics', 'task.stage', 'task.stages', 'task.stream',
  'task.current', 'task.error_item', 'history.changed'];

export function connectEvents(onEvent, onStatus) {
  const es = new EventSource('/api/events');
  es.onopen = () => onStatus(true);
  es.onerror = () => onStatus(false);   // EventSource переподключится сам
  for (const type of EVENT_TYPES) {
    es.addEventListener(type, (e) => {
      try { onEvent(type, JSON.parse(e.data)); } catch (err) { console.error('bad event', type, err); }
    });
  }
  window.addEventListener('foliant-stop-events', () => es.close());   // после выхода переподключаться не нужно
  return es;
}
