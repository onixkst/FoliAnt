import { html, useEffect, useState } from '../lib.js';
import { useStore, setState, state, toast } from '../store.js';
import { t, has, loadLang } from '../i18n.js';
import { put, del, get } from '../api.js';
import { ProfilesCard, HardwareProfilesCard } from '../components/profiles.js';
import { DiagnosticsCard } from '../components/diagnostics.js';
import { PageHeader, Switch, HelpButton } from '../components/common.js';
import { ACTIONS, bindings, defaultHotkeys, comboFromEvent, isAcceptable } from '../hotkeys.js';

const GROUPS = ['ui', 'window', 'tasks', 'notify', 'files', 'paths'];

async function save(key, value) {
  const before = state.settings[key];
  setState({ settings: { ...state.settings, [key]: value } });
  try {
    await put('/settings', { values: { [key]: value } });
    if (key === 'ui.language') await loadLang(value);
    if (key === 'notify.system' && value && 'Notification' in window && Notification.permission === 'default') {
      await Notification.requestPermission();
    }
  } catch (e) {
    setState({ settings: { ...state.settings, [key]: before } });
    toast('error', 'toast.setting_failed', { reason: e.message });
  }
}

function Control({ def, value, locked }) {
  const [draft, setDraft] = useState(null);
  const id = `set-${def.key}`;
  if (def.type === 'bool') {
    return html`<${Switch} checked=${value} disabled=${locked} onChange=${(v) => save(def.key, v)} />`;
  }
  if (def.type === 'enum') {
    return html`<select id=${id} class="input" value=${value} disabled=${locked} onChange=${(e) => save(def.key, e.target.value)}>
      ${def.options.map((o) => html`<option value=${o}>${t(`setting.${def.key}.opt.${o}`)}</option>`)}</select>`;
  }
  const num = def.type === 'int' || def.type === 'float';
  const commit = () => {
    if (draft === null) return;
    const v = num ? Number(draft) : draft;
    setDraft(null);
    if (v !== value) save(def.key, v);
  };
  return html`<input id=${id} class="input" type=${num ? 'number' : 'text'} min=${def.min ?? undefined} max=${def.max ?? undefined}
      value=${draft ?? value} disabled=${locked} onInput=${(e) => setDraft(e.target.value)} onBlur=${commit}
      onKeyDown=${(e) => { if (e.key === 'Enter') commit(); }} />`;
}

function HotkeysCard() {
  useStore((s) => s.settings['ui.hotkeys']);
  const capturing = useStore((s) => s.hotkeyCapture);
  const [hint, setHint] = useState(null);
  const current = bindings();
  const store = (next) => save('ui.hotkeys', next);
  useEffect(() => {
    if (!capturing) return undefined;
    const onKey = (e) => {
      e.preventDefault(); e.stopPropagation();
      if (e.key === 'Escape') { setHint(null); setState({ hotkeyCapture: null }); return; }
      const combo = comboFromEvent(e);
      if (!combo) return;
      if (!isAcceptable(combo)) { setHint(t('hotkeys.need_modifier')); return; }
      const other = ACTIONS.find((a) => a !== capturing && current[a] === combo);
      if (other) { setHint(t('hotkeys.conflict', { action: t(`hotkey.${other}`) })); return; }
      setHint(null); setState({ hotkeyCapture: null });
      store({ ...current, [capturing]: combo });
    };
    window.addEventListener('keydown', onKey, true);
    return () => window.removeEventListener('keydown', onKey, true);
  }, [capturing, state.settings['ui.hotkeys']]);
  const defaults = defaultHotkeys();
  return html`<section class="card"><h2>${t('hotkeys.title')}</h2>
    <p class="muted">${t('hotkeys.desc')}</p>
    ${ACTIONS.map((a) => html`<div class="setting-row" key=${a}>
      <div class="setting-text"><label>${t(`hotkey.${a}`)}</label></div>
      <div class="setting-control">
        <button type="button" class=${`btn small kbd-btn${capturing === a ? ' capturing' : ''}`} onClick=${() => { setHint(null); setState({ hotkeyCapture: capturing === a ? null : a }); }}>
          ${capturing === a ? t('hotkeys.press') : (current[a] || t('hotkeys.disabled'))}</button>
        <button type="button" class="btn small" disabled=${!current[a]} onClick=${() => store({ ...current, [a]: '' })}>${t('hotkeys.disable')}</button>
        <button type="button" class="btn small" disabled=${current[a] === defaults[a]} onClick=${() => store({ ...current, [a]: defaults[a] })}>${t('hotkeys.reset')}</button>
      </div></div>`)}
    ${hint ? html`<div class="banner warn" role="alert">${hint}</div>` : null}
  </section>`;
}

function LicensesCard() {
  const [lic, setLic] = useState(null);
  const [text, setText] = useState(null);
  useEffect(() => { get('/system/licenses').then(setLic).catch(() => {}); }, []);
  if (!lic) return null;
  return html`<details class="adv-details"><summary>${t('about.licenses')}</summary>
    <table class="table"><thead><tr><th>${t('about.lic.component')}</th><th>${t('about.lic.version')}</th><th>${t('about.lic.license')}</th></tr></thead>
    <tbody>${lic.components.map((c) => html`<tr key=${c.name}><td>${c.name}</td><td>${c.version}</td><td>${c.license}</td></tr>`)}</tbody></table>
    <p class="muted small-text">${t('about.lic.files', { files: lic.files.join(', ') })}</p>
    ${lic.text_available ? html`<button type="button" class="btn small" onClick=${() => get('/system/licenses/text').then((r) => setText(r.text)).catch(() => {})}>${t('about.lic.show_text')}</button>` : null}
    ${text ? html`<pre class="mono-box tall" tabindex="0">${text}</pre>` : null}</details>`;
}

export function SettingsPage() {
  const schema = useStore((s) => s.schema);
  const values = useStore((s) => s.settings);
  const sys = useStore((s) => s.sys);
  useStore((s) => s.rev);
  return html`<${PageHeader} title=${t('nav.settings')} />
    ${GROUPS.map((g) => {
      const defs = schema.filter((d) => d.group === g && !d.hidden);
      if (!defs.length) return null;
      return html`<section class="card" key=${g}><h2>${t(`settings.group.${g}`)}</h2>
        ${defs.map((d) => html`<div class="setting-row" key=${d.key}>
          <div class="setting-text"><label for=${`set-${d.key}`}>${t(`setting.${d.key}`)}</label>
            ${has(`setting.${d.key}.desc`) ? html`<div class="muted">${t(`setting.${d.key}.desc`)}</div>` : null}</div>
          <div class="setting-control">${d.help ? html`<${HelpButton} id=${d.help} />` : null}
            <${Control} def=${d} value=${values[d.key]} locked=${sys.demo && (d.key === 'ollama.url' || d.key === 'docling.python')} /></div>
        </div>`)}
      </section>`;
    })}
    <${HotkeysCard} />
    <${HardwareProfilesCard} />
    <${ProfilesCard} />
    <${DiagnosticsCard} />
    <section class="card"><h2>${t('settings.group.about')}</h2>
      <dl class="kv">
        <dt>${t('about.version')}</dt><dd>${sys.version}${sys.demo ? ` (${t('demo.badge')})` : ''}</dd>
        <dt>${t('about.python')}</dt><dd>${sys.python} · ${sys.platform}</dd>
        <dt>${t('about.window_mode')}</dt><dd>${sys.window_mode}</dd>
        <dt>${t('about.pywebview')}</dt><dd>${sys.pywebview_installed ? t('common.yes') : t('common.no')}${sys.webview2 ? ` · WebView2 ${sys.webview2}` : ''}</dd>
        <dt>${t('about.fts5')}</dt><dd>${sys.fts5 ? t('common.yes') : t('common.no')}</dd>
        <dt>${t('about.data_dir')}</dt><dd><code>${sys.data_dir}</code></dd>
      </dl><${LicensesCard} /></section>`;
}
