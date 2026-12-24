// Единый выбор файлов/папок: серверный обозреватель ФС, работает в любом режиме окна.
import { html, useEffect, useRef } from '../lib.js';
import { useStore, setState } from '../store.js';
import { t } from '../i18n.js';
import { Icon } from '../icons.js';
import { pushCloser } from '../hotkeys.js';
import { get, post } from '../api.js';
import { usePickerListing } from './picker/listing.js';
import { Places, PathBar, PickerOptions, EntryList, PickerFooter } from './picker/parts.js';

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

export function PickerHost() {
  const picker = useStore((s) => s.picker);
  useStore((s) => s.rev);
  if (!picker) return null;
  return html`<${PickerDialog} opts=${picker.opts} resolve=${picker.resolve} />`;
}

const parentFolder = (p) => p.replace(/[\\/][^\\/]*$/, '') || p;

function PickerDialog({ opts, resolve }) {
  const { mode, exts } = opts;
  const b = usePickerListing(opts);
  const { path, listing, selected, input, load } = b;
  const dialog = useRef(null);

  const close = (result) => { setState({ picker: null }); resolve(result); };
  useEffect(() => pushCloser(() => close(null)), []);
  useEffect(() => { dialog.current?.focus(); }, []);

  const confirm = async (paths) => {
    if (!paths.length) return;
    try { await post('/fs/recent', { paths: mode === 'folder' ? paths : [parentFolder(paths[0])], kind: 'folder' }); } catch { /* не критично */ }
    close(paths);
  };
  // Enter в строке пути: перейти в папку, выбрать файл или подтвердить выбор
  const onEnter = async () => {
    if (input && input !== path) {
      try {
        const st = await get(`/fs/stat?path=${encodeURIComponent(input)}`);
        if (!st.exists) { b.setError('fs_not_found'); return; }
        if (st.is_dir) { load(st.path); return; }
        if (mode !== 'folder') { confirm([st.path]); return; }
      } catch { b.setError('fs_error'); return; }
    }
    if (mode === 'folder') confirm([selected[0] || path]);
    else if (selected.length) confirm(selected);
  };
  // простая ловушка фокуса внутри окна
  const trapFocus = (e) => {
    if (e.key !== 'Tab' || !dialog.current) return;
    const focusable = [...dialog.current.querySelectorAll('button, input, [tabindex="0"]')].filter((x) => !x.disabled);
    if (!focusable.length) return;
    const first = focusable[0]; const last = focusable[focusable.length - 1];
    if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
  };
  const toggle = (p) => {
    if (mode === 'files') b.setSelected(selected.includes(p) ? selected.filter((x) => x !== p) : [...selected, p]);
    else b.setSelected([p]);
  };
  const files = (listing?.entries || []).filter((e) => !e.is_dir);
  const canConfirm = mode === 'folder' ? Boolean(path) : selected.length > 0;
  const title = opts.title || t(`picker.title.${mode}`);
  const chosen = () => (mode === 'folder' ? [selected[0] || path] : selected);
  const useNative = async () => { const r = await pickNative(opts); if (r) confirm(r); };

  return html`<div class="modal-backdrop" onMouseDown=${(e) => { if (e.target === e.currentTarget) close(null); }}>
    <div class="modal picker" role="dialog" aria-modal="true" aria-label=${title} tabindex="-1" ref=${dialog} onKeyDown=${trapFocus}>
      <header class="modal-head"><h2>${title}</h2>
        <button type="button" class="icon-btn" aria-label=${t('common.close')} onClick=${() => close(null)}><${Icon} name="x" /></button></header>
      <div class="picker-body">
        <nav class="picker-places" aria-label=${t('picker.places')}><${Places} roots=${b.roots} path=${path} onGo=${load} onRootsChange=${b.setRoots} /></nav>
        <div class="picker-main">
          <${PathBar} listing=${listing} input=${input} onType=${b.typePath} onGo=${load} onEnter=${onEnter} />
          <${PickerOptions} mode=${mode} exts=${exts} hidden=${b.hidden} onHidden=${b.setHidden} allFiles=${b.allFiles} onAllFiles=${b.setAllFiles}
            files=${files} selected=${selected} onSelect=${b.setSelected} onNative=${nativeAvailable() ? useNative : null} />
          ${b.error ? html`<div class="task-error" role="alert"><${Icon} name="alert" size=${16} /> ${t(`error.${b.error}`)}</div>` : null}
          <${EntryList} mode=${mode} listing=${listing} error=${b.error} selected=${selected} onToggle=${toggle} onOpen=${load} onConfirm=${confirm} />
        </div>
      </div>
      <${PickerFooter} mode=${mode} path=${path} selected=${selected} canConfirm=${canConfirm} onCancel=${() => close(null)} onConfirm=${() => confirm(chosen())} />
    </div></div>`;
}
