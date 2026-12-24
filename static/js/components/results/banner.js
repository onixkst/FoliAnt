// Баннер предупреждений результата: усечённые окна, ошибки окон и итога, неподтверждённые цитаты — с кнопками повтора.
import { html } from '../../lib.js';
import { t, tn } from '../../i18n.js';
import { Icon } from '../../icons.js';
import { WarningList } from '../warnings.js';
import { retryScan } from '../../search-api.js';

const ACTIVE = ['queued', 'running', 'paused', 'cancelling'];
const SHOWN_SEPARATELY = ['PROMPT_TRUNCATED', 'CITATIONS_UNVERIFIED'];     // эти предупреждения баннер показывает своими строками

function BannerRow({ level, title, body, action }) {
  return html`<div class=${`rw-row lvl-${level}`}><${Icon} name="alert" size=${16} />
    <div class="grow"><b>${title}</b>${body ? html`<div>${body}</div>` : null}</div>${action}</div>`;
}

const retryButton = (label, idle, onClick) => html`<button type="button" class="btn small" disabled=${!idle} onClick=${onClick}>${label}</button>`;

export function Banner({ id, task, res }) {
  const truncated = res.windows.truncated.length;
  const errors = res.windows.errors.length;
  const finalFailed = (task.errors || []).some((e) => e.key === 'final');
  const unverified = res.findings.reduce((n, f) => n + f.q_bad, 0);
  const idle = !ACTIVE.includes(task.state);
  const warnings = (task.warnings || []).filter((w) => !SHOWN_SEPARATELY.includes(w.code));
  if (!truncated && !errors && !finalFailed && !unverified && !warnings.length) return null;
  return html`<section class="card result-warnings" aria-label=${t('res.warnings')}>
    ${truncated ? html`<${BannerRow} level="warn" title=${t('warn.PROMPT_TRUNCATED.title')} body=${t('warn.PROMPT_TRUNCATED.body', { count: truncated })}
      action=${retryButton(t('res.retry_truncated'), idle, () => retryScan(id, 'truncated', 0.5))} />` : null}
    ${errors ? html`<${BannerRow} level="error" title=${t('res.errors_title')} body=${tn('res.errors_body', errors)}
      action=${retryButton(t('res.retry_errors'), idle, () => retryScan(id, 'errors'))} />` : null}
    ${finalFailed ? html`<${BannerRow} level="error" title=${t('res.final_failed')} action=${retryButton(t('res.retry_final'), idle, () => retryScan(id, 'final'))} />` : null}
    ${unverified ? html`<${BannerRow} level="warn" title=${t('warn.CITATIONS_UNVERIFIED.title')} body=${t('warn.CITATIONS_UNVERIFIED.body', { n: unverified })} />` : null}
    <${WarningList} warnings=${warnings} />
  </section>`;
}
