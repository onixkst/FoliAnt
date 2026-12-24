// Находки таблицей: сортировка по столбцам, группировка по документам, выбор строк и копирование в TSV.
import { html, useMemo, useState } from '../../lib.js';
import { t } from '../../i18n.js';
import { Switch, CopyButton } from '../common.js';
import { CiteBadges, MARK } from './badges.js';
import { openArgs } from './findings.js';

const COLUMNS = [['doc', 'res.col.doc'], ['page', 'res.col.pages'], ['text', 'res.col.finding'], ['cites', 'res.col.cites'], ['model', 'res.col.model']];
const NO_PAGE = 1e9;       // находки без страницы идут в конец при сортировке по страницам

const sortValue = (f, key) => ({ doc: f.doc, page: f.page_lo ?? NO_PAGE, text: f.text, cites: f.q_bad * 1000 - f.q_ok, model: f.model || '' })[key];

function sortRows(list, { key, dir }) {
  return [...list].sort((a, b) => {
    const x = sortValue(a, key); const y = sortValue(b, key);
    return (x < y ? -1 : x > y ? 1 : 0) * dir || (a.doc_idx - b.doc_idx) || (a.idx - b.idx);
  });
}

const toTsv = (rows) => rows.map((f) => [f.doc, f.where, f.text.replace(/\s+/g, ' '),
  `${MARK.ok}${f.q_ok} ${MARK.near}${f.q_near} ${MARK.bad}${f.q_bad}`, f.model || ''].join('\t')).join('\n');

function SortHeader({ column: [key, label], sort, onSort }) {
  const active = sort.key === key;
  const arrow = active ? (sort.dir > 0 ? ' ▲' : ' ▼') : '';
  return html`<th scope="col" aria-sort=${active ? (sort.dir > 0 ? 'ascending' : 'descending') : 'none'}>
    <button type="button" class="th-btn" onClick=${() => onSort({ key, dir: active ? -sort.dir : 1 })}>${t(label)}${arrow}</button></th>`;
}

function Row({ f, res, open, checked, onToggle }) {
  return html`<tr class=${f.q_bad ? 'row-flag' : ''}>
    <td><input type="checkbox" checked=${checked} aria-label=${t('res.select_row')} onChange=${() => onToggle(f.id)} /></td>
    <td>${f.doc}</td>
    <td class="nowrap"><button type="button" class="ref-link" onClick=${() => open(openArgs(res, f))}>${f.where || '—'}</button></td>
    <td class="cell-text">${f.text}</td><td class="nowrap"><${CiteBadges} f=${f} /></td><td class="muted">${f.model || ''}</td></tr>`;
}

export function Table({ list, res, open }) {
  const [sort, setSort] = useState({ key: 'doc', dir: 1 });
  const [group, setGroup] = useState(false);
  const [selected, setSelected] = useState(new Set());
  const rows = useMemo(() => sortRows(list, sort), [list, sort]);
  const picked = rows.filter((f) => selected.has(f.id));
  const toggle = (id) => {
    const next = new Set(selected);
    if (!next.delete(id)) next.add(id);
    setSelected(next);
  };
  let lastDoc = null;
  const body = rows.map((f) => {
    const header = group && f.doc !== lastDoc ? html`<tr class="group-row"><td colspan="6"><b>${f.doc}</b></td></tr>` : null;
    lastDoc = f.doc;
    return html`${header}<${Row} key=${f.id} f=${f} res=${res} open=${open} checked=${selected.has(f.id)} onToggle=${toggle} />`;
  });
  return html`<div>
    <div class="toolbar"><${Switch} checked=${group} onChange=${setGroup} label=${t('res.group_by_doc')} />
      <${CopyButton} text=${() => toTsv(picked.length ? picked : rows)} label=${picked.length ? t('res.copy_selected', { n: picked.length }) : t('res.copy_all')} /></div>
    <div class="table-wrap"><table class="table results-table"><thead><tr>
      <th><input type="checkbox" aria-label=${t('res.select_all')} checked=${picked.length === rows.length && rows.length > 0}
        onChange=${(e) => setSelected(e.target.checked ? new Set(rows.map((f) => f.id)) : new Set())} /></th>
      ${COLUMNS.map((c) => html`<${SortHeader} column=${c} sort=${sort} onSort=${setSort} />`)}</tr></thead>
      <tbody>${body}</tbody></table></div></div>`;
}
