import { html, useEffect } from '../lib.js';
import { useStore, setState, state } from '../store.js';
import { t, tn } from '../i18n.js';
import { Icon } from '../icons.js';
import { formatDuration, percent } from '../format.js';
import { get, put } from '../api.js';
import { taskTitle } from '../events.js';
import { openExitDialog } from './exitdialog.js';

const ACTIVE = ['queued', 'running', 'paused', 'cancelling'];

export function navigate(page, arg) {
  location.hash = arg ? `#/${page}/${arg}` : `#/${page}`;
}

function OllamaStatus() {
  const o = useStore((s) => s.ollama);
  useEffect(() => {
    let stop = false;
    const poll = async () => {
      try { const r = await get('/ollama/status'); if (!stop) setState({ ollama: r }); } catch { /* сервер недоступен */ }
    };
    poll();
    const id = setInterval(poll, 10000);
    return () => { stop = true; clearInterval(id); };
  }, []);
  const cls = o.state === 'connected' ? 'ok' : (o.state === 'down' || o.state === 'not_found') ? 'err' : 'idle';
  return html`<div class="ollama-status" title=${o.url || ''}>
    <span class=${`dot ${cls}`} aria-hidden="true"></span>
    <span>${o.state === 'connected' ? t('ollama.connected', { version: o.version }) : o.state === 'down' ? t('ollama.down') : o.state === 'not_found' ? t('ollama.not_found') : t('ollama.unknown')}</span></div>`;
}

function ActiveTask() {
  const tasks = useStore((s) => s.tasks);
  useStore((s) => s.rev);
  const active = Object.values(tasks).filter((x) => ACTIVE.includes(x.state)).sort((a, b) => a.created - b.created);
  if (!active.length) return html`<div class="mini-task idle muted">${t('sidebar.no_task')}</div>`;
  const cur = active.find((x) => x.state !== 'queued') || active[0];
  const pct = percent(cur.progress);
  const rem = cur.eta?.remaining;
  return html`<a class="mini-task" href=${`#/task/${cur.id}`} aria-label=${t('sidebar.open_task')}>
    <span class="mini-title">${taskTitle(cur)}</span>
    <span class="progress small"><span class="progress-fill" ref=${(el) => el && el.style.setProperty('--p', `${pct ?? 0}%`)}></span></span>
    <span class="mini-meta">${pct === null ? '' : `${Math.round(pct)} %`} ${rem != null ? `· ${cur.eta.refining ? '≈ ' : ''}${formatDuration(rem)}` : ''}
      ${active.length > 1 ? ` · ${tn('sidebar.more_tasks', active.length - 1)}` : ''}</span></a>`;
}

export function Sidebar() {
  const route = useStore((s) => s.route);
  const sys = useStore((s) => s.sys);
  const collapsed = useStore((s) => s.settings['ui.sidebar_collapsed']);
  useStore((s) => s.rev);
  const items = [['search', 'search'], ['docling', 'docling'], ['models', 'models'], ['history', 'history'], ['settings', 'settings']];
  if (sys.demo || sys.dev) items.push(['lab', 'lab']);
  const toggle = () => {
    setState({ settings: { ...state.settings, 'ui.sidebar_collapsed': !collapsed } });
    put('/settings', { values: { 'ui.sidebar_collapsed': !collapsed } }).catch(() => {});
  };
  return html`<aside class=${`sidebar${collapsed ? ' collapsed' : ''}`}>
    <div class="brand"><img class="logo" src="/img/logo.svg" alt="" width="28" height="28" /><span class="brand-name">FoliAnt</span>
      ${sys.demo ? html`<span class="demo-badge" title=${t('demo.hint')}>${t('demo.badge')}</span>` : null}</div>
    <nav aria-label=${t('nav.main')}>
      <ul>${items.map(([page, icon]) => html`<li><a href=${`#/${page}`} class=${route.page === page ? 'active' : ''}
          aria-current=${route.page === page ? 'page' : undefined} title=${t(`nav.${page}`)}>
          <${Icon} name=${icon} size=${20} /><span class="nav-label">${t(`nav.${page}`)}</span></a></li>`)}</ul>
    </nav>
    <div class="sidebar-bottom">
      ${collapsed ? null : html`<${ActiveTask} />`}
      ${collapsed ? null : html`<${OllamaStatus} />`}
      <div class="sidebar-buttons">
        <button type="button" class="icon-btn collapse-btn" aria-label=${t(collapsed ? 'sidebar.expand' : 'sidebar.collapse')}
                title=${t(collapsed ? 'sidebar.expand' : 'sidebar.collapse')} onClick=${toggle}><${Icon} name="menu" /></button>
        <button type="button" class="btn small exit-btn" aria-label=${t('exit.button')} title=${t('exit.button')} onClick=${openExitDialog}>
          <${Icon} name="power" size=${16} />${collapsed ? null : html` <span>${t('exit.button')}</span>`}</button>
      </div>
    </div></aside>`;
}
