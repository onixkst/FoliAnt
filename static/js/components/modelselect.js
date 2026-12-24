import { html } from '../lib.js';
import { t } from '../i18n.js';
import { formatBytes } from '../format.js';

const label = (m) => `${m.name} · ${formatBytes(m.size)}${m.context_length ? ` · ${t('models.ctx_short', { n: Math.round(m.context_length / 1024) })}` : ''}`;

// kind: 'llm' | 'embedding'; allowEmpty — «та же модель» и т. п.
export function ModelSelect({ models, kind, value, onChange, emptyLabel, id }) {
  const list = (models || []).filter((m) => m.kind === kind);
  const missing = value && !list.some((m) => m.name === value);
  return html`<select id=${id} class="input model-select" value=${value || ''} onChange=${(e) => onChange(e.target.value)}>
    <option value="">${emptyLabel || t('models.not_selected')}</option>
    ${missing ? html`<option value=${value}>${value} (${t('models.missing')})</option>` : null}
    ${list.map((m) => html`<option value=${m.name}>${label(m)}</option>`)}
  </select>`;
}
