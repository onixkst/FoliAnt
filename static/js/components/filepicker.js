// Единый выбор файлов/папок: серверный обозреватель ФС, работает в любом режиме окна.
import { html, useState, useEffect, useRef } from '../lib.js';
import { useStore, setState, state } from '../store.js';
import { t, tn } from '../i18n.js';
import { Icon } from '../icons.js';
import { pushCloser } from '../hotkeys.js';
import { get, post, del } from '../api.js';
import { formatBytes, formatDateTime } from '../format.js';

// opts: { mode: 'file'|'files'|'folder', exts: ['pdf'], title, start }. Возвращает Promise<string[]|null>.
export function pickPaths(opts = {}) {
  return new Promise((resolve) => setState({ picker: { opts: { mode: 'file', exts: [], ...opts }, resolve } }));
}

export const nativeAvailable = () => Boolean(window.pywebview && window.pywebview.api && window.pywebview.api.pick_files);

export async function pickNative(opts = {}) {
  const api = window.pywebview.api;
  if (opts.mode === 'folder') { const p = await api.pick_folder(); return p ? [p] : null; }
  const res = await api.pick_files(opts.exts || [], opts.mode === 'files');
  return res && res.length ? res : null;
}

const joinName = (n) => n;

export function PickerHost() {
  const picker = useStore((s) => s.picker);
  useStore((s) => s.rev);
  if (!picker) return null;
  return html`<${PickerDialog} opts=${picker.opts} resolve=${picker.resolve} />`;
}

function PickerDialog({ opts, resolve }) {
  const { mode, exts } = opts;
  const [roots, setRoots] = useState(null);
  const [path, setPath] = useState(null);
  const [listing, setListing] = useState(null);
  const [error, setError] = useState(null);
  const [selected, setSelected] = useState([]);
  const [input, setInput] = useState('');
  const [hidden, setHidden] = useState(false);
  const [allFiles, setAllFiles] = useState(false);
  const dialog = useRef(null);
  const typed = useRef(false);   // пользователь уже вводит путь: стартовая папка не должна затереть ввод
  const seq = useRef(0);       // номер последнего запроса листинга: запоздавший ответ не должен затирать более новый переход

  const close = (result) => { setState({ picker: null }); resolve(result); };
  useEffect(() => pushCloser(() => close(null)), []);

  const load = async (p, auto = false) => {
    if (!auto) typed.current = false;
    const my = ++seq.current;
    setError(null);
    try {
      const q = new URLSearchParams({ path: p, show_hidden: hidden, dirs_only: mode === 'folder' });
      if (exts.length && !allFiles) q.set('exts', exts.join(','));
      const r = await get(`/fs/list?${q}`);
      if (my !== seq.current) return;
      setListing(r); setPath(r.path); setSelected([]);
      if (!(auto && typed.current)) setInput(r.path);          // стартовый листинг не затирает путь, который пользователь уже начал вводить
    } catch (e) {
      if (my === seq.current) setError(e.code || 'error');
    }
  };

  useEffect(() => {
    get('/fs/roots').then((r) => {
      setRoots(r);
      const start = opts.start || (r.recent.find((x) => x.kind === 'folder')?.path) || r.places[0]?.path || r.drives[0]?.path;
      if (start && seq.current === 0 && !typed.current) load(start, true);       // пользователь успел перейти сам — стартовую папку не открываем
    });
    dialog.current?.focus();
  }, []);
  useEffect(() => { if (path) load(path); }, [hidden, allFiles]);

  const confirm = async (paths) => {
    if (!paths.length) return;
    try { await post('/fs/recent', { paths: mode === 'folder' ? paths : [paths[0].replace(/[\\/][^\\/]*$/, '') || paths[0]], kind: 'folder' }); } catch { /* не критично */ }
    close(paths);
  };
  const onEnter = async () => {
    if (input && input !== path) {
      try {
        const st = await get(`/fs/stat?path=${encodeURIComponent(input)}`);
        if (!st.exists) { setError('fs_not_found'); return; }
        if (st.is_dir) { load(st.path); return; }
        if (mode !== 'folder') { confirm([st.path]); return; }
      } catch { setError('fs_error'); return; }
    }
    if (mode === 'folder') confirm([selected[0] || path]);
    else if (selected.length) confirm(selected);
  };
  const onKey = (e) => {
    if (e.key === 'Tab' && dialog.current) {   // простая ловушка фокуса
      const f = [...dialog.current.querySelectorAll('button, input, [tabindex="0"]')].filter((x) => !x.disabled);
      if (!f.length) return;
      const first = f[0]; const last = f[f.length - 1];
      if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
    }
  };
  const toggle = (p) => {
    if (mode === 'files') setSelected(selected.includes(p) ? selected.filter((x) => x !== p) : [...selected, p]);
    else setSelected([p]);
  };
  const entries = listing?.entries || [];
  const files = entries.filter((e) => !e.is_dir);
  const canConfirm = mode === 'folder' ? Boolean(path) : selected.length > 0;
  const title = opts.title || t(`picker.title.${mode}`);

  const place = (icon, label, p) => html`<li><button type="button" class=${`place${path === p ? ' active' : ''}`} onClick=${() => load(p)} title=${p}>
      <${Icon} name=${icon} size=${16} /> <span>${label}</span></button></li>`;

  return html`<div class="modal-backdrop" onMouseDown=${(e) => { if (e.target === e.currentTarget) close(null); }}>
    <div class="modal picker" role="dialog" aria-modal="true" aria-label=${title} tabindex="-1" ref=${dialog} onKeyDown=${onKey}>
      <header class="modal-head"><h2>${title}</h2>
        <button type="button" class="icon-btn" aria-label=${t('common.close')} onClick=${() => close(null)}><${Icon} name="x" /></button></header>
      <div class="picker-body">
        <nav class="picker-places" aria-label=${t('picker.places')}>
          ${roots ? html`<ul>
            ${roots.places.map((p) => place(p.key === 'home' ? 'home' : 'folder', t(`picker.place.${p.key}`), p.path))}
            ${roots.drives.map((d) => place('drive', d.path, d.path))}</ul>
            ${roots.recent.length ? html`<h4>${t('picker.recent')}
              <button type="button" class="link" onClick=${async () => { await del('/fs/recent'); setRoots({ ...roots, recent: [] }); }}>${t('picker.clear_recent')}</button></h4>
              <ul>${roots.recent.slice(0, 8).map((r) => place('folder', r.path.split(/[\\/]/).filter(Boolean).pop() || r.path, r.path))}</ul>` : null}` : null}
        </nav>
        <div class="picker-main">
          <div class="picker-bar">
            <button type="button" class="icon-btn" disabled=${!listing?.parent} aria-label=${t('picker.up')} title=${t('picker.up')}
                    onClick=${() => listing?.parent && load(listing.parent)}><${Icon} name="up" /></button>
            <input class="input path-input" value=${input} aria-label=${t('picker.path')} spellcheck="false"
                   onInput=${(e) => { typed.current = true; setInput(e.target.value); }} onKeyDown=${(e) => { if (e.key === 'Enter') { e.preventDefault(); onEnter(); } }} />
            <button type="button" class="btn small" onClick=${() => input && load(input)}>${t('picker.go')}</button>
          </div>
          <ol class="crumbs" aria-label=${t('picker.path')}>${(listing?.breadcrumbs || []).map((c) => html`<li><button type="button" class="link" onClick=${() => load(c.path)}>${c.name}</button></li>`)}</ol>
          <div class="picker-opts">
            <label class="chip"><input type="checkbox" checked=${hidden} onChange=${(e) => setHidden(e.target.checked)} /> ${t('picker.show_hidden')}</label>
            ${exts.length && mode !== 'folder' ? html`<label class="chip"><input type="checkbox" checked=${allFiles} onChange=${(e) => setAllFiles(e.target.checked)} /> ${t('picker.all_files')} <span class="muted">(${exts.map((x) => `.${x}`).join(' ')})</span></label>` : null}
            ${mode === 'files' && files.length ? html`<button type="button" class="link" onClick=${() => setSelected(selected.length === files.length ? [] : files.map((f) => f.path))}>${t('picker.select_all')}</button>` : null}
            ${nativeAvailable() ? html`<button type="button" class="btn small" onClick=${async () => { const r = await pickNative(opts); if (r) confirm(r); }}>${t('picker.native')}</button>` : null}
          </div>
          ${error ? html`<div class="task-error" role="alert"><${Icon} name="alert" size=${16} /> ${t(`error.${error}`)}</div>` : null}
          <ul class="file-list" role=${mode === 'files' ? 'listbox' : 'list'} aria-multiselectable=${mode === 'files'}>
            ${entries.length === 0 && listing && !error ? html`<li class="muted pad">${t('picker.empty')}</li>` : null}
            ${entries.map((e) => {
              const isSel = selected.includes(e.path);
              const selectable = mode === 'folder' ? e.is_dir : !e.is_dir;
              return html`<li key=${e.path}><button type="button" class=${`file-row${isSel ? ' selected' : ''}`}
                  aria-selected=${isSel}
                  onClick=${() => { if (selectable) toggle(e.path); }}
                  onDblClick=${() => { if (e.is_dir) load(e.path); else if (mode !== 'files') confirm([e.path]); }}
                  onKeyDown=${(ev) => { if (ev.key === 'Enter' && e.is_dir) { ev.preventDefault(); ev.stopPropagation(); load(e.path); } }}>
                ${mode === 'files' && !e.is_dir ? html`<input type="checkbox" tabindex="-1" checked=${isSel} aria-hidden="true" />` : null}
                <${Icon} name=${e.is_dir ? 'folder' : 'file'} size=${16} />
                <span class="fname">${joinName(e.name)}</span>
                <span class="muted fsize">${e.is_dir ? '' : formatBytes(e.size)}</span>
                <span class="muted fdate">${formatDateTime(e.mtime)}</span>
                ${e.is_dir ? html`<span class="open-dir" role="button" tabindex="-1" aria-hidden="true" onClick=${(ev) => { ev.stopPropagation(); load(e.path); }}><${Icon} name="right" size=${14} /></span>` : null}
              </button></li>`;
            })}
          </ul>
          ${listing?.truncated ? html`<div class="muted pad">${t('picker.truncated')}</div>` : null}
        </div>
      </div>
      <footer class="modal-foot">
        <span class="muted">${mode === 'folder' ? (selected[0] || path || '') : selected.length ? tn('picker.selected', selected.length) : ''}</span>
        <span class="spacer"></span>
        <button type="button" class="btn" onClick=${() => close(null)}>${t('common.cancel')}</button>
        <button type="button" class="btn primary" disabled=${!canConfirm}
                onClick=${() => confirm(mode === 'folder' ? [selected[0] || path] : selected)}>
          ${mode === 'folder' ? t('picker.choose_folder') : t('picker.choose')}</button>
      </footer>
    </div></div>`;
}
