import { html } from '../lib.js';
import { useStore, dismissToast } from '../store.js';
import { t } from '../i18n.js';
import { Icon } from '../icons.js';

const ICONS = { success: 'check', error: 'alert', warn: 'alert', info: 'info' };

export function Toasts() {
  const toasts = useStore((s) => s.toasts);
  return html`<div class="toasts" role="status" aria-live="polite">
    ${toasts.map((x) => html`<div class=${`toast toast-${x.kind}`} key=${x.id}>
      <${Icon} name=${ICONS[x.kind] || 'info'} size=${18} />
      <span>${t(x.key, x.params)}</span>
      <button type="button" class="icon-btn" aria-label=${t('common.close')} onClick=${() => dismissToast(x.id)}>
        <${Icon} name="x" size=${14} /></button></div>`)}
  </div>`;
}
