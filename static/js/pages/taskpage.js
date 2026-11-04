import { html, useEffect } from '../lib.js';
import { useStore, setState, state } from '../store.js';
import { t } from '../i18n.js';
import { get } from '../api.js';
import { Icon } from '../icons.js';
import { TaskCard } from '../components/taskcard.js';
import { ScanResults } from '../components/results.js';
import { CompareResults } from '../components/compare.js';

export function TaskPage({ id }) {
  const task = useStore((s) => s.tasks[id]);
  useStore((s) => s.rev);
  useEffect(() => {
    if (!state.tasks[id]) get(`/tasks/${id}`).then((r) => setState({ tasks: { ...state.tasks, [id]: r.task } })).catch(() => {});
  }, [id]);
  return html`<header class="page-header"><a class="btn small" href="#/history"><${Icon} name="left" size=${14} /> ${t('nav.history')}</a></header>
    ${task ? html`<${TaskCard} id=${id} />${['search.scan', 'search.rag', 'search.words'].includes(task.kind) ? html`<${ScanResults} id=${id} />` : null}${task.kind === 'search.compare' ? html`<${CompareResults} id=${id} />` : null}` : html`<p class="muted">${t('task.not_found')}</p>`}`;
}
