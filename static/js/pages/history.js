// История запусков: фильтры, повтор с теми же настройками, продолжение, экспорт, очистка.
import { html, useState } from '../lib.js';
import { useStore } from '../store.js';
import { t } from '../i18n.js';
import { PageHeader, HelpButton } from '../components/common.js';
import { RunDiff } from '../components/rundiff.js';
import { FilterBar, ActionBar } from '../components/history/toolbars.js';
import { HistoryTable } from '../components/history/table.js';
import { useHistoryList, deleteRuns, exportRuns } from '../history-api.js';

export function HistoryPage() {
  const list = useHistoryList();
  const [selected, setSelected] = useState(new Set());
  const [diff, setDiff] = useState(null);
  useStore((s) => s.rev);

  const picked = [...selected];
  // сравнить можно ровно два запуска поиска (не сравнения)
  const comparable = (id) => { const x = list.tasks[id]; return x && x.kind.startsWith('search.') && x.kind !== 'search.compare'; };
  const toggle = (id) => {
    const next = new Set(selected);
    if (!next.delete(id)) next.add(id);
    setSelected(next);
  };
  const remove = async (body, confirmKey, params) => {
    if (!(await deleteRuns(body, confirmKey, params))) return;
    setSelected(new Set());
    await list.reload();
  };

  return html`<${PageHeader} title=${t('nav.history')}><${HelpButton} id="history" /></${PageHeader}>
    <div class="card">
      <${FilterBar} filters=${list.filters} onChange=${list.setFilter} />
      <${ActionBar} selected=${picked} canCompare=${picked.length === 2 && picked.every(comparable)}
        onRemove=${remove} onCompare=${() => setDiff(picked)} onExport=${() => exportRuns(picked.length ? picked : null)} />
      ${list.rows.length === 0 ? html`<p class="muted pad">${t('history.empty')}</p>`
        : html`<${HistoryTable} rows=${list.rows} selected=${selected} onToggle=${toggle} onSelectAll=${(ids) => setSelected(new Set(ids))} />`}
      ${diff ? html`<${RunDiff} a=${diff[0]} b=${diff[1]} onClose=${() => setDiff(null)} />` : null}
      ${list.more ? html`<div class="pad"><button type="button" class="btn" onClick=${list.loadMore}>${t('history.load_more')}</button></div>` : null}
    </div>`;
}
