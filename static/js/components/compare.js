// Результат сравнения моделей и настроек (2–4 стороны): метрики, согласие по окнам, итоги рядом, окна колонками.
import { html, useState } from '../lib.js';
import { useStore } from '../store.js';
import { t } from '../i18n.js';
import { Icon } from '../icons.js';
import { HelpButton } from './common.js';
import { ViewerPanel } from './viewerpanel.js';
import { ScanResults } from './results.js';
import { ExportBar } from './exportbar.js';
import { loadScanResult } from '../search-api.js';
import { useCompareReport } from '../compare-state.js';
import { Metrics, Agreement, Pairs } from './compare/metrics.js';
import { Finals } from './compare/finals.js';
import { WindowRow } from './compare/windows.js';

// Фильтр окон по классу согласия: «все» и классы отчёта с числом окон.
function ClassFilter({ rep, filter, onChange }) {
  return html`<div class="chips">${['all', ...rep.classes].map((c) => html`<label class=${`chip${filter === c ? ' active' : ''}`} key=${c}>
    <input type="radio" name="cmp-filter" checked=${filter === c} onChange=${() => onChange(c)} />
    ${c === 'all' ? t('cmp.filter_all') : `${t(`cmp.cls.${c}`)} (${rep.agreement[c]})`}</label>`)}</div>`;
}

export function CompareResults({ id }) {
  const task = useStore((s) => s.tasks[id]);
  useStore((s) => s.rev);
  const { rep, windows, filter, setFilter, reload, running } = useCompareReport(id, task);
  const [target, setTarget] = useState(null);
  if (!task || !rep) return null;

  const open = (w) => setTarget({ md: w.md_path, name: w.doc, page: w.page_lo || undefined, pageHi: w.page_hi || undefined, highlights: [], key: Date.now() });
  const count = windows.length !== rep.windows.length ? `${windows.length} / ${rep.windows.length}` : windows.length;
  const onUsed = () => { reload(); loadScanResult(id).catch(() => {}); };
  return html`<div class=${`results${target ? ' with-viewer' : ''}`}><div class="results-main">
    <section class="card"><div class="final-head"><h2>${t('cmp.title')} <${HelpButton} id="compare_models" /></h2><span class="spacer"></span></div>
      <${ExportBar} id=${id} disabled=${running} />
      <${Metrics} rep=${rep} /></section>
    <section class="card"><h3>${t('cmp.agreement')}</h3><${Agreement} ag=${rep.agreement} classes=${rep.classes} /><${Pairs} rep=${rep} /></section>
    <${Finals} id=${id} rep=${rep} canUse=${!running} onUsed=${onUsed} />
    <section class="card"><div class="res-head"><h2>${t('cmp.windows')} <span class="muted">(${count})</span></h2>
        <span class="spacer"></span><${ClassFilter} rep=${rep} filter=${filter} onChange=${setFilter} /></div>
      ${windows.length ? html`<div class="feed">${windows.map((w) => html`<${WindowRow} w=${w} open=${open} labels=${rep.labels} key=${`${w.doc_idx}:${w.idx}`} />`)}</div>`
        : html`<p class="muted pad">${running ? t('cmp.waiting') : t('res.empty_filtered')}</p>`}</section>
    ${rep.used ? html`<section class="card"><p><${Icon} name="info" size=${16} /> ${t('cmp.used_note', { side: rep.used })}</p></section><${ScanResults} id=${id} />` : null}
  </div>${target ? html`<${ViewerPanel} key=${target.key} target=${target} onClose=${() => setTarget(null)} />` : null}</div>`;
}
