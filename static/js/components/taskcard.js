// Карточка задачи (п. 4.1): три режима детализации, ETA, управление, журнал.
import { html, useState, useEffect, useRef, useMemo } from '../lib.js';
import { useStore, setState, state } from '../store.js';
import { t, tn, has, getLang } from '../i18n.js';
import { Icon } from '../icons.js';
import { formatDuration, percent, formatDateTime } from '../format.js';
import { post, put, get } from '../api.js';
import { taskTitle, mergeLog } from '../events.js';
import { Segmented, CopyButton, saveTextFile } from './common.js';
import { toast } from '../store.js';

const ACTIVE = ['queued', 'running', 'paused', 'cancelling'];
const METRICS = ['tokens_per_s', 'prompt_tokens', 'vram_gb', 'gpu_util'];
const METRIC_UNITS = { tokens_per_s: '', prompt_tokens: '', vram_gb: ' GB', gpu_util: ' %' };

const clock = (ts) => new Date(ts * 1000).toLocaleTimeString(getLang(), { hour12: false });

async function command(id, action) {
  try { await post(`/tasks/${id}/${action}`); } catch (e) { toast('error', 'toast.command_failed', { reason: e.message }); }
}

// Режим карточки хранится в настройке ui.task_detail (на сервере: localStorage в pywebview ненадёжен)
export function setTaskDetail(mode) {
  setState({ settings: { ...state.settings, 'ui.task_detail': mode } });
  put('/settings', { values: { 'ui.task_detail': mode } }).catch(() => {});
}

export function StateBadge({ task }) {
  const key = task.pausing ? 'state.pausing' : `state.${task.state}`;
  return html`<span class=${`badge st-${task.state}${task.pausing ? ' st-pausing' : ''}`}>${t(key)}</span>`;
}

function Controls({ task }) {
  const id = task.id;
  const btn = (action, icon, label, cls = '') => html`
    <button type="button" class=${`btn small ${cls}`} onClick=${() => command(id, action)}>
      <${Icon} name=${icon} size=${14} /> ${label}</button>`;
  const s = task.state;
  const out = [];
  if (s === 'running' && !task.pausing) out.push(btn('pause', 'pause', t('task.pause')));
  if (s === 'running' && task.pausing) out.push(btn('resume', 'play', t('task.cancel_pause')));
  if (s === 'paused') out.push(btn('resume', 'play', t('task.resume'), 'primary'));
  if (['queued', 'running', 'paused'].includes(s)) out.push(btn('cancel', 'stop', t('task.cancel'), 'danger'));
  if (s === 'cancelling') out.push(html`<span class="muted">${t('task.cancelling')}</span>`);
  if (s === 'interrupted' && task.resumable) out.push(btn('continue', 'play', t('task.continue'), 'primary'));
  if (['done', 'failed', 'canceled', 'interrupted'].includes(s)) out.push(btn('retry', 'retry', t('task.retry')));
  if (!ACTIVE.includes(s) && task.errors.length && task.supports_retry_failed) {
    out.push(btn('retry-failed', 'retry', t('task.retry_failed', { n: task.errors.length })));
  }
  return html`<div class="task-controls">${out}</div>`;
}

function ProgressBar({ task }) {
  const pct = percent(task.progress);
  const active = task.state === 'running';
  const indeterminate = pct === null && ACTIVE.includes(task.state);
  return html`<div class=${`progress${active ? ' running' : ''}${task.state === 'paused' ? ' paused' : ''}${indeterminate ? ' indeterminate' : ''}`}
      role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow=${pct === null ? undefined : Math.round(pct)}
      aria-label=${taskTitle(task)}>
    <div class=${`progress-fill fill-${task.state}`} ref=${(el) => el && el.style.setProperty('--p', `${pct ?? 0}%`)}></div>
  </div>`;
}

function Times({ task }) {
  const e = task.eta || {};
  const finished = !ACTIVE.includes(task.state);
  if (finished) {
    return html`<div class="times">
      <span>${t('time.total_final')}: <b>${formatDuration(e.elapsed)}</b></span>
      ${task.finished ? html`<span class="muted">${formatDateTime(task.finished)}</span>` : null}</div>`;
  }
  const rem = e.remaining === null || e.remaining === undefined ? '—'
    : `${e.refining ? '≈ ' : ''}${formatDuration(e.remaining)}`;
  return html`<div class="times" aria-live="off">
    <span>${t('time.elapsed')}: <b>${formatDuration(e.elapsed)}</b></span>
    <span>${t('time.remaining')}: <b>${rem}</b>${e.refining && e.remaining != null ? html` <em class="muted">${t('time.refining')}</em>` : null}</span>
    <span>${t('time.total_est')}: <b>${e.total == null ? '—' : `${e.refining ? '≈ ' : ''}${formatDuration(e.total)}`}</b></span>
  </div>`;
}

function ProgressText({ task }) {
  const p = task.progress || {};
  const pct = percent(p);
  return html`<div class="progress-text">
    <span class="pct">${pct === null ? '' : `${Math.round(pct)} %`}</span>
    <span>${tn(`unit.${p.unit || 'items'}`, Math.round(p.done || 0))}${p.total ? ` / ${p.total}` : ''}</span>
    ${task.queue_reason ? html`<span class="muted">${t('task.queued_busy', { title: task.queue_reason.title, pos: task.queue_reason.position })}</span>` : null}
  </div>`;
}

function StageChain({ task }) {
  if (!task.stages.length) return null;
  const active = task.active_stage?.key;
  const running = task.state === 'running';
  return html`<ol class="stages" aria-label=${t('task.stages')}>
    ${task.stages.map((s, i) => {
      const isActive = running && s.key === active;
      const params = task.active_stage?.params || {};
      return html`<li key=${s.key} class=${`stage${isActive ? ' active' : ''}`} aria-current=${isActive ? 'step' : undefined}>
        <span class="stage-n">${i + 1}</span>
        <span>${t(s.label_key, params)}</span></li>`;
    })}
  </ol>`;
}

function Counters({ task }) {
  const entries = Object.entries(task.counters || {});
  if (!entries.length && !task.warnings.length && !task.errors.length) return null;
  return html`<div class="counters">
    ${entries.map(([k, v]) => html`<span class="counter"><b>${v}</b> ${has(`counter.${k}`) ? t(`counter.${k}`) : k}</span>`)}
    ${task.warnings.length ? html`<span class="counter warn"><${Icon} name="alert" size=${14} /> <b>${task.warnings.length}</b> ${t('task.warnings')}</span>` : null}
    ${task.errors.length ? html`<span class="counter err"><${Icon} name="alert" size=${14} /> <b>${task.errors.length}</b> ${t('task.errors')}</span>` : null}
  </div>`;
}

export function WarningList({ warnings }) {
  if (!warnings.length) return null;
  return html`<ul class="warn-list">${warnings.map((w, i) => html`<li key=${i} class=${`warn-item lvl-${w.level}`}>
    <${Icon} name=${w.level === 'info' ? 'info' : 'alert'} size=${16} />
    <div><b>${has(`warn.${w.code}.title`) ? t(`warn.${w.code}.title`, w.params) : w.code}</b>
      ${has(`warn.${w.code}.body`) ? html`<div>${t(`warn.${w.code}.body`, w.params)}</div>` : null}
      ${has(`warn.${w.code}.action`) ? html`<div class="muted">${t(`warn.${w.code}.action`, w.params)}</div>` : null}
    </div></li>`)}</ul>`;
}

function ErrorList({ task }) {
  if (!task.errors.length) return null;
  return html`<details class="error-list"><summary>${t('task.errors_list', { n: task.errors.length })}</summary>
    <ul>${task.errors.map((e) => html`<li><b>${e.label}</b>: ${e.message}</li>`)}</ul></details>`;
}

function errorText(task) {
  if (!task.error) return null;
  return task.error.startsWith('code:') ? t(`error.${task.error.slice(5)}`) : task.error;
}

// --- Подробный режим --------------------------------------------------------
function LogView({ task }) {
  const entries = useStore((s) => s.logs[task.id]);
  const [levels, setLevels] = useState({ info: true, warn: true, error: true });
  const [query, setQuery] = useState('');
  const [auto, setAuto] = useState(true);
  const box = useRef(null);
  useEffect(() => {
    if (entries === undefined) get(`/tasks/${task.id}/log?limit=500`).then((r) => mergeLog(task.id, r.log)).catch(() => {});
  }, [task.id]);
  const shown = useMemo(() => (entries || []).filter((e) => levels[e.level] && (!query || e.message.toLowerCase().includes(query.toLowerCase()))),
    [entries, levels, query]);
  useEffect(() => { if (auto && box.current) box.current.scrollTop = box.current.scrollHeight; }, [shown, auto]);
  const textOf = () => shown.map((e) => `${clock(e.ts)} [${e.level}] ${e.message}`).join('\n');
  return html`<div class="log">
    <div class="log-bar">
      ${['info', 'warn', 'error'].map((l) => html`<label class=${`chip lvl-${l}`}><input type="checkbox" checked=${levels[l]}
          onChange=${(e) => setLevels({ ...levels, [l]: e.target.checked })} /> ${t(`log.level.${l}`)}</label>`)}
      <input type="search" class="input small" placeholder=${t('log.search')} aria-label=${t('log.search')}
             value=${query} onInput=${(e) => setQuery(e.target.value)} />
      <label class="chip"><input type="checkbox" checked=${auto} onChange=${(e) => setAuto(e.target.checked)} /> ${t('log.autoscroll')}</label>
      <${CopyButton} text=${textOf} />
      <button type="button" class="btn small" onClick=${() => saveTextFile(`${task.id}.log`, textOf())}>
        <${Icon} name="download" size=${14} /> ${t('log.save')}</button>
    </div>
    <pre class="log-box" ref=${box} tabindex="0" aria-label=${t('log.title')}>${shown.length ? shown.map((e) => html`<div class=${`log-line lvl-${e.level}`} key=${e.id}><span class="ts">${clock(e.ts)}</span> ${e.message}</div>`) : html`<span class="muted">${t('log.empty')}</span>`}</pre>
  </div>`;
}

function DetailPanel({ task }) {
  const stream = useStore((s) => s.streams[task.id]);
  const m = task.metrics || {};
  const shown = METRICS.filter((k) => m[k] !== undefined);
  return html`<div class="detail">
    ${shown.length ? html`<div class="metrics">${shown.map((k) => html`<div class="metric"><span class="muted">${t(`metric.${k}`)}</span><b>${m[k]}${METRIC_UNITS[k]}</b></div>`)}</div>` : null}
    <div class="detail-grid">
      <div><h4>${t('task.current_request')}</h4><pre class="mono-box">${task.current || '—'}</pre></div>
      <div><h4>${t('task.model_stream')}</h4><pre class="mono-box">${stream || '—'}</pre></div>
    </div>
    <${LogView} task=${task} />
  </div>`;
}

export function TaskCard({ id, compact }) {
  const task = useStore((s) => s.tasks[id]);
  const mode = useStore((s) => s.settings['ui.task_detail']);
  useStore((s) => s.rev);
  if (!task) return null;
  const active = ACTIVE.includes(task.state);
  const err = errorText(task);
  return html`<article class=${`task-card st-${task.state}`} aria-label=${taskTitle(task)}>
    <header class="task-head">
      <div class="task-title"><h3>${taskTitle(task)}</h3><${StateBadge} task=${task} /></div>
      ${compact ? null : html`<${Segmented} value=${mode} ariaLabel=${t('task.detail_mode')} onChange=${setTaskDetail}
        options=${[{ value: 'minimal', label: t('task.mode.minimal') }, { value: 'animated', label: t('task.mode.animated') },
          { value: 'detailed', label: t('task.mode.detailed') }]} />`}
    </header>
    <${ProgressBar} task=${task} />
    <${ProgressText} task=${task} />
    <${Times} task=${task} />
    ${mode !== 'minimal' && !compact ? html`<${StageChain} task=${task} /><${Counters} task=${task} />` : null}
    ${err ? html`<div class="task-error"><${Icon} name="alert" size=${16} /> ${err}</div>` : null}
    ${!compact ? html`<${WarningList} warnings=${task.warnings} /><${ErrorList} task=${task} />` : null}
    <${Controls} task=${task} />
    ${mode === 'detailed' && !compact ? html`<${DetailPanel} task=${task} />` : null}
  </article>`;
}
