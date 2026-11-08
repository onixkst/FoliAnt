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

// Строка параметра: подпись (с именем параметра), элемент управления со справкой «?» и пояснение под ним.
export const ParamRow = ({ htmlFor, label, pname, help, hint, children }) => html`
  <div class="param-row"><label for=${htmlFor}>${label}${pname ? html` <code class="pname">${pname}</code>` : null}</label>
    <div class="param-control">${children}${help ? html`<${HelpButton} id=${help} />` : null}</div>
    ${hint ? html`<div class="muted small-text">${hint}</div>` : null}</div>`;

export function TrafficLight({ level, label }) {
  return html`<span class=${`traffic tl-${level}`} role="status"><span class="dot" aria-hidden="true"></span>${label}</span>`;
}

// Полоса заполнения памяти (ОЗУ, VRAM): обычный цвет, жёлтый от 80 %, красный от 92 %.
const usageFill = (percent) => (percent >= 92 ? 'fill-failed' : percent >= 80 ? 'fill-warn' : '');

export function UsageBar({ percent, label }) {
  const p = Math.max(0, Math.min(100, percent));
  return html`<div class="progress" role="progressbar" aria-label=${label} aria-valuemin="0" aria-valuemax="100" aria-valuenow=${Math.round(p)}>
    <span class=${`progress-fill ${usageFill(p)}`} ref=${(el) => el && el.style.setProperty('--p', `${p}%`)}></span></div>`;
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
