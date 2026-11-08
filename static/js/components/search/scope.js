// Область анализа: какие готовые документы и папки участвуют, фильтр, добавление файлов и папок.
import { html, useEffect, useState } from '../../lib.js';
import { useStore } from '../../store.js';
import { t, tn } from '../../i18n.js';
import { Icon } from '../../icons.js';
import { HelpButton } from '../common.js';
import { pickPaths, nativeAvailable, pickNative } from '../filepicker.js';
import { loadDocs } from '../../docling-api.js';
import { saveTargets } from '../../search-api.js';

const baseName = (p) => p.split(/[\\/]/).pop();
const isUnder = (child, folder) => child.startsWith(folder.replace(/[\\/]+$/, '') + (child.includes('\\') ? '\\' : '/'));
const hasExtension = (p) => /\.[A-Za-z0-9]{1,5}$/.test(baseName(p));

function ExtraTargets({ extras, folders, onRemove }) {
  if (!extras.length) return null;
  return html`<ul class="chips" aria-label=${t('search.extra_targets')}>${extras.map((p) => html`<li class="chip-tag" title=${p}>
      <${Icon} name=${folders.includes(p) ? 'folder' : 'file'} size=${13} /> ${baseName(p) || p}
      <button type="button" class="icon-btn" aria-label=${t('common.remove')} onClick=${() => onRemove(p)}><${Icon} name="x" size=${12} /></button></li>`)}</ul>`;
}

function DocRow({ doc, checked, viaFolder, onToggle }) {
  const level = doc.quality?.level;
  return html`<label class="scope-row">
    <input type="checkbox" checked=${checked} disabled=${viaFolder} onChange=${() => onToggle(doc.md_path)} />
    <span class="scope-name">${baseName(doc.md_path)}</span>
    <span class="muted small-text">${doc.pages ? tn('unit.pages', doc.pages) : ''}</span>
    ${level && level !== 'green' ? html`<span class=${`dot ${level === 'red' ? 'err' : 'warn'}`} title=${t(`docling.quality.${level}`)}></span>` : null}
  </label>`;
}

export function Scope({ targets }) {
  const docs = useStore((s) => s.docling?.docs) || [];
  const outDir = useStore((s) => s.settings['docling.output_dir']);
  const [filter, setFilter] = useState('');
  useEffect(() => { loadDocs().catch(() => {}); }, []);

  const docPaths = new Set(docs.map((d) => d.md_path));
  const extras = targets.filter((p) => !docPaths.has(p));
  const folders = extras.filter((p) => !hasExtension(p));
  const coveredByFolder = (p) => folders.some((f) => isUnder(p, f));
  const shown = docs.filter((d) => !filter || d.md_path.toLowerCase().includes(filter.toLowerCase()));

  const toggle = (p) => saveTargets(targets.includes(p) ? targets.filter((x) => x !== p) : [...targets, p]);
  const setMany = (list, on) => {
    const set = new Set(targets);
    for (const p of list) { if (on) set.add(p); else set.delete(p); }
    saveTargets([...set]);
  };
  const add = async (mode) => {
    const opts = mode === 'folder' ? { mode: 'folder', title: t('search.pick_folder') } : { mode: 'files', exts: ['md'], title: t('search.pick_files') };
    const picked = nativeAvailable() ? await pickNative(opts) : await pickPaths(opts);
    if (picked && picked.length) saveTargets([...new Set([...targets, ...picked])]);
  };

  return html`<section class="card"><h2>${t('search.scope')} <${HelpButton} id="search_scope" /></h2>
    <div class="toolbar">
      <input type="search" class="input" placeholder=${t('search.scope_filter')} aria-label=${t('search.scope_filter')} value=${filter} onInput=${(e) => setFilter(e.target.value)} />
      <button type="button" class="btn small" onClick=${() => setMany(shown.map((d) => d.md_path), true)}>${t('search.select_shown')}</button>
      <button type="button" class="btn small" onClick=${() => setMany(docs.map((d) => d.md_path), false)}>${t('search.select_none')}</button>
      ${outDir ? html`<button type="button" class="btn small" title=${outDir} onClick=${() => saveTargets([outDir])}>${t('search.whole_workfolder')}</button>` : null}
      <span class="spacer"></span>
      <button type="button" class="btn small" onClick=${() => add('folder')}><${Icon} name="folder" size=${14} /> ${t('search.add_folder')}</button>
      <button type="button" class="btn small" onClick=${() => add('files')}><${Icon} name="file" size=${14} /> ${t('search.add_files')}</button>
    </div>
    <${ExtraTargets} extras=${extras} folders=${folders} onRemove=${toggle} />
    ${docs.length === 0 ? html`<p class="muted pad">${t('search.no_docs')}</p>` : html`
      <div class="scope-list" role="group" aria-label=${t('search.scope')}>${shown.map((d) => {
        const viaFolder = coveredByFolder(d.md_path);
        return html`<${DocRow} key=${d.id} doc=${d} viaFolder=${viaFolder} checked=${viaFolder || targets.includes(d.md_path)} onToggle=${toggle} />`;
      })}</div>`}
    <p class="muted small-text">${tn('search.selected', targets.length)}</p>
  </section>`;
}
