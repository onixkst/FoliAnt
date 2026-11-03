// Оценка VRAM (п. 5.5 ТЗ): светофор, разбивка «веса / KV-кэш / запас», сверка с фактом из /api/ps.
import { html } from '../lib.js';
import { t } from '../i18n.js';
import { TrafficLight, HelpButton } from './common.js';
import { Icon } from '../icons.js';

const LEVEL = { green: 'green', yellow: 'yellow', red: 'red', unknown: 'unknown' };

export function VramBar({ est }) {
  const total = Math.max(est.available_gb || 0, est.total_gb);
  const seg = (v) => `${Math.min(100, (v / total) * 100)}%`;
  const ref = (el, v) => el && el.style.setProperty('--w', seg(v));
  return html`<div class="vram-bar" role="img" aria-label=${t('vram.bar')}>
    <span class="seg-weights" ref=${(el) => ref(el, est.weights_gb)}></span>
    <span class="seg-kv" ref=${(el) => ref(el, est.kv_gb)}></span>
    <span class="seg-over" ref=${(el) => ref(el, est.overhead_gb)}></span>
    ${est.available_gb ? html`<span class="vram-limit" ref=${(el) => el && el.style.setProperty('--x', seg(est.available_gb))}></span>` : null}
  </div>`;
}

export function VramCard({ data, model, numCtx }) {
  if (!model) return html`<p class="muted">${t('vram.pick_model')}</p>`;
  if (!data) return html`<p class="muted">…</p>`;
  const e = data.estimate;
  const level = LEVEL[e.level] || 'unknown';
  const fact = data.fact;
  return html`<div class="vram">
    <div class="vram-head"><${TrafficLight} level=${level === 'unknown' ? 'yellow' : level} label=${t(`vram.level.${level}`)} />
      <span class="muted">${t('vram.approx')}</span> <${HelpButton} id="vram_estimate" /></div>
    <${VramBar} est=${e} />
    <dl class="kv vram-kv">
      <dt><span class="swatch sw-weights"></span>${t('vram.weights')}</dt><dd>${e.weights_gb} ${t('size.gb')}</dd>
      <dt><span class="swatch sw-kv"></span>${t('vram.kv', { ctx: numCtx })}</dt><dd>${e.kv_gb} ${t('size.gb')}</dd>
      <dt><span class="swatch sw-over"></span>${t('vram.overhead')}</dt><dd>${e.overhead_gb} ${t('size.gb')}</dd>
      <dt><b>${t('vram.total')}</b></dt><dd><b>${e.total_gb} ${t('size.gb')}</b></dd>
      <dt>${t('vram.available')}</dt><dd>${e.available_gb == null ? '—' : `${e.available_gb} ${t('size.gb')}`}</dd>
      ${e.margin_gb != null ? html`<dt>${t('vram.margin')}</dt><dd>${e.margin_gb > 0 ? '+' : ''}${e.margin_gb} ${t('size.gb')}</dd>` : null}
    </dl>
    ${e.reasons.includes('rough_no_arch') ? html`<p class="muted"><${Icon} name="info" size=${14} /> ${t('vram.rough_no_arch')}</p>` : null}
    ${e.reasons.includes('rough_arch') ? html`<p class="muted"><${Icon} name="info" size=${14} /> ${t('vram.rough_arch')}</p>` : null}
    ${e.reasons.includes('no_gpu') ? html`<p class="muted"><${Icon} name="info" size=${14} /> ${t('vram.no_gpu')}</p>` : null}
    ${data.model_max_ctx && numCtx > data.model_max_ctx ? html`<p class="muted">${t('vram.ctx_over', { max: data.model_max_ctx })}</p>` : null}
    ${fact ? html`<p class="vram-fact"><b>${t('vram.fact')}</b>: ${fact.size_vram_gb} / ${fact.size_gb} ${t('size.gb')}
      (${Math.round((fact.gpu_fraction || 0) * 100)} % ${t('vram.on_gpu')})${fact.partly_on_cpu ? html` — <span class="err-text">${t('vram.partly_cpu')}</span>` : null}</p>` : null}
  </div>`;
}
