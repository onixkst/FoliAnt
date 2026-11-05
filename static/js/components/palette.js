// Быстрый переход между разделами и к активным задачам (Ctrl+K): поиск по названию, стрелки и Enter.
import { html, useEffect, useMemo, useRef, useState } from '../lib.js';
import { useStore, state } from '../store.js';
import { t } from '../i18n.js';
import { Icon } from '../icons.js';
import { pushCloser } from '../hotkeys.js';
import { taskTitle } from '../events.js';

const PAGES = ['search', 'docling', 'models', 'history', 'settings'];

export function Palette() {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState('');
  const [cursor, setCursor] = useState(0);
  const input = useRef(null);
  const tasks = useStore((s) => s.tasks);
  useStore((s) => s.rev);
  const unregister = useRef(null);
  // Закрыватель регистрируется сразу при открытии, а не после отрисовки: Esc, нажатый тотчас после Ctrl+K, должен закрыть палитру.
  const hide = () => { if (unregister.current) { unregister.current(); unregister.current = null; } setOpen(false); };
  useEffect(() => {
    const show = () => {
      setQuery(''); setCursor(0); setOpen(true);
      if (!unregister.current) unregister.current = pushCloser(hide);
    };
    window.addEventListener('foliant-palette', show);
    return () => { window.removeEventListener('foliant-palette', show); if (unregister.current) unregister.current(); };
  }, []);
  useEffect(() => { if (open && input.current) input.current.focus(); }, [open]);
  const items = useMemo(() => {
    const pages = [...PAGES, ...(state.sys.demo || state.sys.dev ? ['lab'] : [])].map((p) => ({ key: p, icon: p, label: t(`nav.${p}`), hash: `#/${p}` }));
    const active = Object.values(tasks).filter((x) => ['running', 'paused', 'queued', 'pausing'].includes(x.state))
      .map((x) => ({ key: x.id, icon: 'lab', label: `${t('palette.task')}: ${taskTitle(x)}`, hash: `#/task/${x.id}` }));
    const q = query.trim().toLowerCase();
    return [...active, ...pages].filter((i) => !q || i.label.toLowerCase().includes(q));
  }, [open, query, tasks, state.rev]);
  if (!open) return null;
  const go = (item) => { if (item) { location.hash = item.hash; hide(); } };
  const onKey = (e) => {
    if (e.key === 'ArrowDown') { e.preventDefault(); setCursor((c) => Math.min(c + 1, items.length - 1)); }
    else if (e.key === 'ArrowUp') { e.preventDefault(); setCursor((c) => Math.max(c - 1, 0)); }
    else if (e.key === 'Enter') { e.preventDefault(); go(items[cursor]); }
  };
  return html`<div class="modal-backdrop palette-backdrop" onMouseDown=${(e) => { if (e.target === e.currentTarget) hide(); }}>
    <div class="modal palette" role="dialog" aria-label=${t('palette.title')}>
      <input ref=${input} class="input palette-input" placeholder=${t('palette.placeholder')} value=${query}
             onInput=${(e) => { setQuery(e.target.value); setCursor(0); }} onKeyDown=${onKey} />
      <ul class="palette-list" role="listbox">
        ${items.length ? items.map((i, n) => html`<li key=${i.key} role="option" aria-selected=${n === cursor}>
          <button type="button" class=${`palette-item${n === cursor ? ' active' : ''}`} onMouseEnter=${() => setCursor(n)} onClick=${() => go(i)}>
            <${Icon} name=${i.icon} size=${18} /><span>${i.label}</span></button></li>`)
          : html`<li class="muted pad">${t('palette.empty')}</li>`}
      </ul></div></div>`;
}
