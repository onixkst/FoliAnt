// Части окна выбора файлов: места слева, строка пути, переключатели, список записей, нижняя панель.
import { html } from '../../lib.js';
import { t, tn } from '../../i18n.js';
import { Icon } from '../../icons.js';
import { del } from '../../api.js';
import { formatBytes, formatDateTime } from '../../format.js';

const lastSegment = (p) => p.split(/[\\/]/).filter(Boolean).pop() || p;

function Place({ icon, label, target, current, onGo }) {
  return html`<li><button type="button" class=${`place${current === target ? ' active' : ''}`} onClick=${() => onGo(target)} title=${target}>
    <${Icon} name=${icon} size=${16} /> <span>${label}</span></button></li>`;
}

export function Places({ roots, path, onGo, onRootsChange }) {
  if (!roots) return null;
  const place = (icon, label, target) => html`<${Place} icon=${icon} label=${label} target=${target} current=${path} onGo=${onGo} />`;
  const clearRecent = async () => { await del('/fs/recent'); onRootsChange({ ...roots, recent: [] }); };
  return html`<ul>
      ${roots.places.map((p) => place(p.key === 'home' ? 'home' : 'folder', t(`picker.place.${p.key}`), p.path))}
      ${roots.drives.map((d) => place('drive', d.path, d.path))}</ul>
    ${roots.recent.length ? html`<h4>${t('picker.recent')} <button type="button" class="link" onClick=${clearRecent}>${t('picker.clear_recent')}</button></h4>
      <ul>${roots.recent.slice(0, 8).map((r) => place('folder', lastSegment(r.path), r.path))}</ul>` : null}`;
}

export function PathBar({ listing, input, onType, onGo, onEnter }) {
  return html`<div class="picker-bar">
      <button type="button" class="icon-btn" disabled=${!listing?.parent} aria-label=${t('picker.up')} title=${t('picker.up')}
              onClick=${() => listing?.parent && onGo(listing.parent)}><${Icon} name="up" /></button>
      <input class="input path-input" value=${input} aria-label=${t('picker.path')} spellcheck="false"
             onInput=${(e) => onType(e.target.value)} onKeyDown=${(e) => { if (e.key === 'Enter') { e.preventDefault(); onEnter(); } }} />
      <button type="button" class="btn small" onClick=${() => input && onGo(input)}>${t('picker.go')}</button>
    </div>
    <ol class="crumbs" aria-label=${t('picker.path')}>${(listing?.breadcrumbs || []).map((c) => html`<li><button type="button" class="link" onClick=${() => onGo(c.path)}>${c.name}</button></li>`)}</ol>`;
}

export function PickerOptions({ mode, exts, hidden, onHidden, allFiles, onAllFiles, files, selected, onSelect, onNative }) {
  const allSelected = selected.length === files.length;
  return html`<div class="picker-opts">
    <label class="chip"><input type="checkbox" checked=${hidden} onChange=${(e) => onHidden(e.target.checked)} /> ${t('picker.show_hidden')}</label>
    ${exts.length && mode !== 'folder' ? html`<label class="chip"><input type="checkbox" checked=${allFiles} onChange=${(e) => onAllFiles(e.target.checked)} /> ${t('picker.all_files')}
      <span class="muted">(${exts.map((x) => `.${x}`).join(' ')})</span></label>` : null}
    ${mode === 'files' && files.length ? html`<button type="button" class="link" onClick=${() => onSelect(allSelected ? [] : files.map((f) => f.path))}>${t('picker.select_all')}</button>` : null}
    ${onNative ? html`<button type="button" class="btn small" onClick=${onNative}>${t('picker.native')}</button>` : null}
  </div>`;
}

function EntryRow({ e, mode, selected, onToggle, onOpen, onConfirm }) {
  const isSel = selected.includes(e.path);
  const selectable = mode === 'folder' ? e.is_dir : !e.is_dir;
  const enterFolder = (ev) => { if (ev.key === 'Enter' && e.is_dir) { ev.preventDefault(); ev.stopPropagation(); onOpen(e.path); } };
  return html`<li><button type="button" class=${`file-row${isSel ? ' selected' : ''}`} aria-selected=${isSel}
      onClick=${() => { if (selectable) onToggle(e.path); }}
      onDblClick=${() => { if (e.is_dir) onOpen(e.path); else if (mode !== 'files') onConfirm([e.path]); }}
      onKeyDown=${enterFolder}>
    ${mode === 'files' && !e.is_dir ? html`<input type="checkbox" tabindex="-1" checked=${isSel} aria-hidden="true" />` : null}
    <${Icon} name=${e.is_dir ? 'folder' : 'file'} size=${16} />
    <span class="fname">${e.name}</span>
    <span class="muted fsize">${e.is_dir ? '' : formatBytes(e.size)}</span>
    <span class="muted fdate">${formatDateTime(e.mtime)}</span>
    ${e.is_dir ? html`<span class="open-dir" role="button" tabindex="-1" aria-hidden="true" onClick=${(ev) => { ev.stopPropagation(); onOpen(e.path); }}><${Icon} name="right" size=${14} /></span>` : null}
  </button></li>`;
}

export function EntryList({ mode, listing, error, selected, onToggle, onOpen, onConfirm }) {
  const entries = listing?.entries || [];
  return html`<ul class="file-list" role=${mode === 'files' ? 'listbox' : 'list'} aria-multiselectable=${mode === 'files'}>
      ${entries.length === 0 && listing && !error ? html`<li class="muted pad">${t('picker.empty')}</li>` : null}
      ${entries.map((e) => html`<${EntryRow} key=${e.path} e=${e} mode=${mode} selected=${selected} onToggle=${onToggle} onOpen=${onOpen} onConfirm=${onConfirm} />`)}
    </ul>
    ${listing?.truncated ? html`<div class="muted pad">${t('picker.truncated')}</div>` : null}`;
}

export function PickerFooter({ mode, path, selected, canConfirm, onCancel, onConfirm }) {
  const summary = mode === 'folder' ? (selected[0] || path || '') : selected.length ? tn('picker.selected', selected.length) : '';
  return html`<footer class="modal-foot">
    <span class="muted">${summary}</span>
    <span class="spacer"></span>
    <button type="button" class="btn" onClick=${onCancel}>${t('common.cancel')}</button>
    <button type="button" class="btn primary" disabled=${!canConfirm} onClick=${onConfirm}>${mode === 'folder' ? t('picker.choose_folder') : t('picker.choose')}</button>
  </footer>`;
}
