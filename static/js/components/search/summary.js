// Сводка перед запуском: сколько файлов и окон, индекс, оценка времени, предупреждения.
import { html } from '../../lib.js';
import { t } from '../../i18n.js';
import { formatDuration } from '../../format.js';
import { WarningList } from '../warnings.js';

const Metric = ({ label, value }) => html`<div><span class="muted">${label}</span><b>${value}</b></div>`;

function TimeHint({ plan }) {
  if (plan.est_seconds) return html`<p class="muted small-text">${t('search.sum.time_hint', { s: plan.sec_per_window.toFixed(1) })}</p>`;
  return html`<p class="muted small-text">${t('search.sum.time_none_hint')}</p>`;
}

function CompareSummary({ compare }) {
  let time = ` · ${t('cmp.sum_time_unknown')}`;
  if (compare.est_seconds) {
    const total = formatDuration(compare.est_seconds);
    time = ` · ${compare.sides > 2 ? t('cmp.sum_time_n', { total }) : t('cmp.sum_time', { a: formatDuration(compare.est_a), b: formatDuration(compare.est_b), total })}`;
  }
  return html`<p class="cmp-sum"><b>${t('cmp.sum', { n: compare.n, all: compare.n_all })}</b>${time}</p>`;
}

export function Summary({ plan, busy, error, mode, cmp }) {
  if (error) return html`<p class="err-text">${error}</p>`;
  if (!plan) return html`<p class="muted">${busy ? t('search.summary_loading') : t('search.summary_none')}</p>`;
  const isScan = mode === 'scan';
  const showWindows = isScan || mode === 'hybrid';
  const estimate = plan.est_seconds ? `≈ ${formatDuration(plan.est_seconds)}` : t('search.sum.time_unknown');
  return html`<div class="summary" aria-live="polite">
    <div class="summary-grid">
      <${Metric} label=${t('search.sum.files')} value=${plan.files} />
      ${showWindows ? html`<${Metric} label=${t(mode === 'hybrid' ? 'search.sum.windows_possible' : 'search.sum.windows')} value=${`${plan.approx ? '≈ ' : ''}${plan.windows}`} />` : null}
      ${plan.index ? html`<${Metric} label=${t('search.sum.index')} value=${`${plan.index.fresh} / ${plan.index.total}`} />` : null}
      <${Metric} label=${t('search.sum.chars')} value=${`${Math.round(plan.chars / 1000)} ${t('search.sum.k')}`} />
      ${isScan ? html`<${Metric} label=${t('search.sum.time')} value=${estimate} />` : null}
    </div>
    ${isScan ? html`<${TimeHint} plan=${plan} />` : null}
    ${cmp && plan.compare ? html`<${CompareSummary} compare=${plan.compare} />` : null}
    ${plan.unreadable?.length ? html`<p class="err-text">${t('search.sum.unreadable', { names: plan.unreadable.slice(0, 3).join(', ') })}</p>` : null}
    <${WarningList} warnings=${plan.warnings} withFixes=${true} />
  </div>`;
}
