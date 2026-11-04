import { html, useState } from '../lib.js';
import { Icon } from '../icons.js';
import { t } from '../i18n.js';
import { setState } from '../store.js';

export const HelpButton = ({ id }) => html`
  <button type="button" class="icon-btn help-btn" aria-label=${t('help.open')} title=${t('help.open')}
          onClick=${() => setState({ help: id })}><${Icon} name="help" size=${16} /></button>`;

export const Switch = ({ checked, onChange, label, disabled }) => html`
  <label class="switch">
    <input type="checkbox" role="switch" checked=${checked} disabled=${disabled}
           onChange=${(e) => onChange(e.target.checked)} />
    <span class="switch-track" aria-hidden="true"><span class="switch-thumb"></span></span>
    ${label ? html`<span class="switch-label">${label}</span>` : null}
  </label>`;

// options: [{value, label}]
export const Segmented = ({ value, options, onChange, ariaLabel }) => html`
  <div class="segmented" role="group" aria-label=${ariaLabel}>
    ${options.map((o) => html`
      <button type="button" class=${value === o.value ? 'seg active' : 'seg'} aria-pressed=${value === o.value}
              title=${o.title || ''} onClick=${() => onChange(o.value)}>${o.label}</button>`)}
  </div>`;

export const PageHeader = ({ title, children }) => html`
  <header class="page-header"><h1>${title}</h1><div class="page-actions">${children}</div></header>`;

export const Placeholder = ({ stage }) => html`
  <div class="card placeholder"><${Icon} name="info" size=${22} />
    <p>${t('page.placeholder', { stage })}</p></div>`;

export function TrafficLight({ level, label }) {
  return html`<span class=${`traffic tl-${level}`} role="status"><span class="dot" aria-hidden="true"></span>${label}</span>`;
}

export function CopyButton({ text, label }) {
  const [done, setDone] = useState(false);
  const copy = async () => {
    const value = await text();                   // text() может быть асинхронной (например, Markdown с сервера)
    try { await navigator.clipboard.writeText(value); } catch {
      const ta = document.createElement('textarea'); ta.value = value; document.body.appendChild(ta);
      ta.select(); document.execCommand('copy'); ta.remove();
    }
    setDone(true); setTimeout(() => setDone(false), 1500);
  };
  return html`<button type="button" class="btn small" onClick=${copy}>
    <${Icon} name=${done ? 'check' : 'copy'} size=${14} /> ${done ? t('common.copied') : (label || t('common.copy'))}</button>`;
}

export function saveTextFile(name, text) {
  const url = URL.createObjectURL(new Blob([text], { type: 'text/plain;charset=utf-8' }));
  const a = document.createElement('a');
  a.href = url; a.download = name; document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
