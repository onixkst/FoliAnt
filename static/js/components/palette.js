// Быстрый переход между разделами и к активным задачам (Ctrl+K): поиск по названию, стрелки и Enter.
import { html, useEffect, useMemo, useState } from '../lib.js';
import { useStore, state } from '../store.js';
import { t } from '../i18n.js';
import { Icon } from '../icons.js';
import { closePalette } from '../hotkeys.js';
import { taskTitle } from '../events.js';
import { visiblePages } from '../nav.js';

// Поле получает фокус сразу после вставки в страницу (в микрозадаче, до любых событий ввода): символы, набранные тотчас после Ctrl+K, не теряются.
// Атрибут autofocus и эффект срабатывают позже.
const focusSoon = (el) => { if (el) queueMicrotask(() => el.focus()); };

// Разделы и активные задачи, подходящие под запрос.
function buildItems(tasks, query) {
  const pages = visiblePages(state.sys).map((p) => ({ key: p.id, icon: p.icon, label: t(`nav.${p.id}`), hash: `#/${p.id}` }));
  const active = Object.values(tasks).filter((x) => ['running', 'paused', 'queued', 'pausing'].includes(x.state))
    .map((x) => ({ key: x.id, icon: 'lab', label: `${t('palette.task')}: ${taskTitle(x)}`, hash: `#/task/${x.id}` }));
  const q = query.trim().toLowerCase();
  return [...active, ...pages].filter((i) => !q || i.label.toLowerCase().includes(q));
}

export function Palette() {
  const open = useStore((s) => s.palette);
  const [query, setQuery] = useState('');
  const [cursor, setCursor] = useState(0);
  const tasks = useStore((s) => s.tasks);
  useStore((s) => s.rev);
  useEffect(() => { if (!open) { setQuery(''); setCursor(0); } }, [open]);
  const items = useMemo(() => buildItems(tasks, query), [open, query, tasks, state.rev]);
  if (!open) return null;
  const go = (item) => { if (item) { location.hash = item.hash; closePalette(); } };
  const onKey = (e) => {
    if (e.key === 'ArrowDown') { e.preventDefault(); setCursor((c) => Math.min(c + 1, items.length - 1)); }
    else if (e.key === 'ArrowUp') { e.preventDefault(); setCursor((c) => Math.max(c - 1, 0)); }
    else if (e.key === 'Enter') { e.preventDefault(); go(buildItems(tasks, e.target.value)[cursor]); }   // по тексту в поле: перерисовка после ввода могла ещё не случиться
  };
  return html`<div class="modal-backdrop palette-backdrop" onMouseDown=${(e) => { if (e.target === e.currentTarget) closePalette(); }}>
    <div class="modal palette" role="dialog" aria-label=${t('palette.title')}>
      <input ref=${focusSoon} class="input palette-input" placeholder=${t('palette.placeholder')} value=${query}
             onInput=${(e) => { setQuery(e.target.value); setCursor(0); }} onKeyDown=${onKey} />
      <ul class="palette-list" role="listbox">
        ${items.length ? items.map((i, n) => html`<li key=${i.key} role="option" aria-selected=${n === cursor}>
          <button type="button" class=${`palette-item${n === cursor ? ' active' : ''}`} onMouseEnter=${() => setCursor(n)} onClick=${() => go(i)}>
            <${Icon} name=${i.icon} size=${18} /><span>${i.label}</span></button></li>`)
          : html`<li class="muted pad">${t('palette.empty')}</li>`}
      </ul></div></div>`;
}
