// Таблицы моделей: загруженные сейчас и установленные (LLM / эмбеддинги) с выбором активной.
import { html } from '../../lib.js';
import { t, tn } from '../../i18n.js';
import { put } from '../../api.js';
import { Icon } from '../../icons.js';
import { formatBytes } from '../../format.js';
import { TrafficLight, HelpButton } from '../common.js';
import { loadModels, unloadModels } from '../../models-api.js';

const OTHER_KIND = { llm: 'embedding', embedding: 'llm' };

function expiresIn(iso) {
  const ms = Date.parse(iso) - Date.now();
  if (!Number.isFinite(ms)) return '—';
  if (ms <= 0) return t('models.expires_now');
  const m = Math.round(ms / 60000);
  return m >= 1 ? t('models.expires_min', { n: m }) : t('models.expires_soon');
}

const Capabilities = ({ caps }) => (caps ? caps.map((c) => html`<span class="cap">${c}</span>`) : html`<span class="muted">${t('models.caps_unknown')}</span>`);

// Вид модели (LLM / эмбеддинг) определяется автоматически; пользователь может пометить вручную или сбросить пометку.
function KindButton({ model, kind }) {
  const setKind = async (value) => {
    await put('/models/kind', { model: model.name, kind: value });
    loadModels(false).catch(() => {});
  };
  if (model.kind_source === 'manual') return html`<button type="button" class="btn small" onClick=${() => setKind(null)}>${t('models.kind.reset')}</button>`;
  const other = OTHER_KIND[kind];
  return html`<button type="button" class="btn small" title=${t('models.kind.mark_hint')} onClick=${() => setKind(other)}>${t(`models.kind.mark_${other}`)}</button>`;
}

function ModelRow({ model: m, kind, active, onPick }) {
  const isActive = m.name === active;
  const onGpu = m.loaded && m.loaded.size_vram >= m.loaded.size * 0.97;
  return html`<tr class=${isActive ? 'row-active' : ''}>
    <td><b>${m.name}</b>${m.show_error ? html` <span class="err-text" title=${m.show_error}><${Icon} name="alert" size=${14} /></span>` : null}</td>
    <td>${[m.family, m.parameter_size, m.quantization].filter(Boolean).join(' · ') || '—'}</td>
    <td>${formatBytes(m.size)}</td>
    <td>${m.context_length ? tn('models.ctx_tokens', m.context_length) : '—'}</td>
    <td><${Capabilities} caps=${m.capabilities} /></td>
    <td>${m.loaded ? html`<${TrafficLight} level=${onGpu ? 'green' : 'yellow'} label=${t('models.loaded')} />` : html`<span class="muted">—</span>`}</td>
    <td class="row-actions">
      <button type="button" class="btn small" onClick=${() => onPick(m)} disabled=${isActive}>${isActive ? t('models.active_mark') : t('models.make_active')}</button>
      ${m.loaded ? html`<button type="button" class="btn small" onClick=${() => unloadModels(m.name)}>${t('models.unload')}</button>` : null}
      <${KindButton} model=${m} kind=${kind} />
    </td></tr>`;
}

export function ModelsTable({ models, kind, active, onPick }) {
  const rows = models.filter((m) => m.kind === kind);
  const columns = ['name', 'family', 'size', 'ctx', 'caps', 'state'];
  return html`<section class="card"><h2>${t(`models.group.${kind}`)} <span class="muted">(${rows.length})</span></h2>
    ${rows.length === 0 ? html`<p class="muted">${t('models.empty')}</p>` : html`
    <div class="table-wrap"><table class="table models-table">
      <thead><tr>${columns.map((c) => html`<th>${t(`models.col.${c}`)}</th>`)}<th></th></tr></thead>
      <tbody>${rows.map((m) => html`<${ModelRow} key=${m.name} model=${m} kind=${kind} active=${active} onPick=${onPick} />`)}</tbody></table></div>`}
  </section>`;
}

// Светофор по доле модели в видеопамяти: полностью — зелёный, больше половины — жёлтый, иначе красный.
const loadedLevel = (frac) => (frac >= 0.97 ? 'green' : frac >= 0.5 ? 'yellow' : 'red');

function LoadedRow({ p }) {
  const frac = p.size ? p.size_vram / p.size : 0;
  return html`<tr><td><b>${p.name}</b></td>
    <td><${TrafficLight} level=${loadedLevel(frac)} label=${`${formatBytes(p.size_vram)} (${Math.round(frac * 100)} %)`} /></td>
    <td>${formatBytes(Math.max(0, p.size - p.size_vram))}</td><td>${expiresIn(p.expires_at)}</td>
    <td class="row-actions"><button type="button" class="btn small" onClick=${() => unloadModels(p.name)}>${t('models.unload')}</button></td></tr>`;
}

export function LoadedCard({ ps }) {
  return html`<section class="card"><h2>${t('models.loaded_now')} <${HelpButton} id="keep_alive" /></h2>
    ${ps.length === 0 ? html`<p class="muted">${t('models.loaded_none')}</p>` : html`
    <div class="table-wrap"><table class="table"><thead><tr><th>${t('models.col.name')}</th><th>${t('models.loaded.vram')}</th>
      <th>${t('models.loaded.ram')}</th><th>${t('models.loaded.until')}</th><th></th></tr></thead>
      <tbody>${ps.map((p) => html`<${LoadedRow} key=${p.name} p=${p} />`)}</tbody></table></div>
    <div class="row"><button type="button" class="btn" onClick=${() => unloadModels(null)}>${t('models.unload_all')}</button></div>`}
  </section>`;
}
