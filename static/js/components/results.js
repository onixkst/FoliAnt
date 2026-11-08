// Результаты полного скана: итог, предупреждения, находки лентой / таблицей / со ссылками, просмотрщик источника.
import { html } from '../lib.js';
import { useStore } from '../store.js';
import { t } from '../i18n.js';
import { ViewerPanel } from './viewerpanel.js';
import { ExportBar } from './exportbar.js';
import { FinalAnswer } from './results/final.js';
import { Banner } from './results/banner.js';
import { Feed } from './results/findings.js';
import { Table } from './results/table.js';
import { HybridSelection, RecallReport } from './results/hybrid.js';
import { FindingsHeader, FindingsFilter } from './results/findings-head.js';
import { useScanResults, useSourceViewer, ACTIVE_STATES } from '../results-state.js';

export function ScanResults({ id }) {
  const task = useStore((s) => s.tasks[id]);
  const view = useStore((s) => s.settings['ui.results_view']) || 'linked';
  useStore((s) => s.rev);
  const data = useScanResults(id, task);
  const viewer = useSourceViewer(id, task);
  const { res } = data;
  if (!task || !res) return null;

  const running = ACTIVE_STATES.includes(task.state);
  const linked = view === 'linked';
  const noFindings = res.findings.length === 0;
  const body = noFindings ? html`<p class="muted pad">${running ? t('res.waiting') : t('res.nothing')}</p>`
    : view === 'table' ? html`<${Table} list=${data.list} res=${res} open=${viewer.open} />`
      : html`<${Feed} list=${data.list} res=${res} linked=${linked} open=${viewer.open} onMark=${data.mark} />`;
  return html`<div class=${`results${viewer.target ? ' with-viewer' : ''}`}>
    <div class="results-main">
      ${!res.final_text && !noFindings && !running ? html`<section class="card"><${ExportBar} id=${id} /></section>` : null}
      ${res.final_text ? html`<${FinalAnswer} id=${id} res=${res} linked=${linked} open=${viewer.open} />`
        : !running && res.has_result && noFindings ? html`<section class="card"><p>${t('res.nothing')}</p></section>` : null}
      <${HybridSelection} stat=${res.stat} />
      <${Banner} id=${id} task=${task} res=${res} />
      <${RecallReport} recall=${data.recall} onClose=${data.closeRecall} />
      <section class="card">
        <${FindingsHeader} id=${id} task=${task} res=${res} shown=${data.list.length} view=${view} running=${running} qstats=${data.qstats}
          recallBusy=${data.recallBusy} onCheckHybrid=${data.checkHybrid} />
        <${FindingsFilter} filter=${data.filter} docs=${data.docs} onChange=${data.setFilter} />
        ${body}
      </section>
    </div>
    ${viewer.target ? html`<${ViewerPanel} key=${viewer.target.key} target=${viewer.target} onClose=${viewer.close} />` : null}
  </div>`;
}
