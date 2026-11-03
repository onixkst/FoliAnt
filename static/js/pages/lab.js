// Лаборатория (только демо/dev): проверка движка задач, выбора файлов, предупреждений и тостов.
import { html, useState } from '../lib.js';
import { useStore, toast } from '../store.js';
import { t } from '../i18n.js';
import { post } from '../api.js';
import { PageHeader, Switch, HelpButton } from '../components/common.js';
import { TaskCard } from '../components/taskcard.js';
import { pickPaths } from '../components/filepicker.js';
import { DropZone } from '../components/dropzone.js';

const ACTIVE = ['queued', 'running', 'paused', 'cancelling'];
const nums = (s) => s.split(/[ ,;]+/).filter(Boolean).map(Number).filter(Number.isFinite);

export function LabPage() {
  const tasks = useStore((s) => s.tasks);
  useStore((s) => s.rev);
  const [f, setF] = useState({ steps: 30, step_seconds: 0.5, unit: 'windows', uneven: true, stream: true,
    fail: '7', warn: '5', crash_at: 0 });
  const [picked, setPicked] = useState([]);
  const set = (k) => (e) => setF({ ...f, [k]: e.target.type === 'checkbox' ? e.target.checked : e.target.value });
  const run = async (count = 1) => {
    for (let i = 0; i < count; i++) {
      try {
        await post('/tasks', { kind: 'demo.fake', params: { steps: Number(f.steps), step_seconds: Number(f.step_seconds),
          unit: f.unit, uneven: f.uneven, stream: f.stream, fail_steps: nums(f.fail), warn_steps: nums(f.warn),
          crash_at: Number(f.crash_at) } });
      } catch (e) { toast('error', 'toast.command_failed', { reason: e.message }); }
    }
  };
  const recent = Object.values(tasks).filter((x) => x.kind === 'demo.fake').sort((a, b) => b.created - a.created);
  const shown = [...recent.filter((x) => ACTIVE.includes(x.state)).reverse(), ...recent.filter((x) => !ACTIVE.includes(x.state)).slice(0, 2)];
  const pick = async (mode) => { const r = await pickPaths({ mode, exts: ['pdf', 'md'] }); if (r) setPicked(r); };

  return html`<${PageHeader} title=${t('nav.lab')} />
    <section class="card"><h2>${t('lab.task.title')} <${HelpButton} id="eta_window" /></h2>
      <div class="form-grid">
        <label>${t('lab.steps')}<input class="input" type="number" min="1" max="2000" value=${f.steps} onInput=${set('steps')} /></label>
        <label>${t('lab.step_seconds')}<input class="input" type="number" step="0.1" min="0" value=${f.step_seconds} onInput=${set('step_seconds')} /></label>
        <label>${t('lab.unit')}<select class="input" value=${f.unit} onChange=${set('unit')}>
          ${['windows', 'pages', 'files', 'chunks'].map((u) => html`<option value=${u}>${t(`unitname.${u}`)}</option>`)}</select></label>
        <label>${t('lab.fail_steps')}<input class="input" value=${f.fail} onInput=${set('fail')} /></label>
        <label>${t('lab.warn_steps')}<input class="input" value=${f.warn} onInput=${set('warn')} /></label>
        <label>${t('lab.crash_at')}<input class="input" type="number" min="0" value=${f.crash_at} onInput=${set('crash_at')} /></label>
      </div>
      <div class="row">
        <${Switch} checked=${f.uneven} onChange=${(v) => setF({ ...f, uneven: v })} label=${t('lab.uneven')} />
        <${Switch} checked=${f.stream} onChange=${(v) => setF({ ...f, stream: v })} label=${t('lab.stream')} />
      </div>
      <div class="row">
        <button type="button" class="btn primary" onClick=${() => run(1)}>${t('lab.run')}</button>
        <button type="button" class="btn" onClick=${() => run(3)}>${t('lab.run3')}</button>
      </div>
    </section>
    ${shown.map((x) => html`<${TaskCard} key=${x.id} id=${x.id} />`)}
    <section class="card"><h2>${t('lab.files.title')}</h2>
      <div class="row">
        <button type="button" class="btn" onClick=${() => pick('file')}>${t('lab.pick_file')}</button>
        <button type="button" class="btn" onClick=${() => pick('files')}>${t('lab.pick_files')}</button>
        <button type="button" class="btn" onClick=${() => pick('folder')}>${t('lab.pick_folder')}</button>
      </div>
      <${DropZone} onPaths=${setPicked} exts=${['pdf', 'md']} />
      ${picked.length ? html`<ul class="picked">${picked.map((p) => html`<li><code>${p}</code></li>`)}</ul>` : null}
    </section>
    <section class="card"><h2>${t('lab.toasts.title')}</h2><div class="row">
      ${['success', 'info', 'warn', 'error'].map((k) => html`<button type="button" class="btn" onClick=${() => toast(k, 'lab.toast.sample', { kind: k })}>${k}</button>`)}
    </div></section>`;
}
