// Список предупреждений с кнопкой автоисправления (каталог п. 11 ТЗ; тексты — warn.<CODE>.* в i18n).
import { html } from '../lib.js';
import { t, has } from '../i18n.js';
import { Icon } from '../icons.js';
import { applyFix } from '../models-api.js';

function fixLabel(fix) {
  if (fix.kind === 'set_param') return t('fix.set_param', { key: fix.key, value: fix.value });
  if (fix.kind === 'open_page') return t(`fix.open_page.${fix.page}`);
  return t(`fix.${fix.kind}`);
}

export function WarningList({ warnings, withFixes = false }) {
  if (!warnings || !warnings.length) return null;
  return html`<ul class="warn-list">${warnings.map((w, i) => html`<li key=${`${w.code}${i}`} class=${`warn-item lvl-${w.level}`}>
    <${Icon} name=${w.level === 'info' ? 'info' : 'alert'} size=${16} />
    <div class="warn-text">${w.params && w.params.side ? html`<span class="cap side-badge">${w.params.side}</span> ` : null}<b>${has(`warn.${w.code}.title`) ? t(`warn.${w.code}.title`, w.params) : w.code}</b>
      ${has(`warn.${w.code}.body`) ? html`<div>${t(`warn.${w.code}.body`, w.params)}</div>` : null}
      ${has(`warn.${w.code}.action`) ? html`<div class="muted">${t(`warn.${w.code}.action`, w.params)}</div>` : null}
      ${withFixes && w.fix ? html`<div class="warn-fix"><button type="button" class="btn small" onClick=${() => applyFix(w.fix)}>${fixLabel(w.fix)}</button></div>` : null}
    </div></li>`)}</ul>`;
}
