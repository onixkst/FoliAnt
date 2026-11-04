// Выбор источника и список файлов к обработке (п. 6.3 ТЗ).
import { html, useState, useEffect, useRef } from '../../lib.js';
import { useStore } from '../../store.js';
import { t, tn } from '../../i18n.js';
import { post } from '../../api.js';
import { formatBytes, formatDuration } from '../../format.js';
import { Icon } from '../../icons.js';
import { Switch, HelpButton } from '../common.js';
import { pickPaths, nativeAvailable, pickNative } from '../filepicker.js';
import { DropZone } from '../dropzone.js';
import { saveOptions } from '../../docling-api.js';

export function SourceCard({ source, onSource, files, onFiles }) {
  const spec = useStore((s) => s.docling?.spec);
  const values = spec?.values;
  const [path, setPath] = useState(source?.path || '');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [formats, setFormats] = useState(null);       // выбранные форматы
  const [summary, setSummary] = useState(null);
  const [allFormats, setAllFormats] = useState([]);
  const seq = useRef(0);

  // paths — один или несколько путей (несколько файлов: перетаскивание или выбор «Файл»); у каждого файла свой корень для имени результата
  const doScan = async (paths, recursive = values?.recursive ?? true) => {
    const list = (Array.isArray(paths) ? paths : [paths]).filter(Boolean);
    if (!list.length) return;
    setBusy(true); setError(null);
    try {
      const results = await Promise.all(list.map((p) => post('/docling/scan', { path: p, recursive })));
      const seen = new Set();
      const all = results.flatMap((r) => r.files.map((f) => ({ ...f, root: r.root }))).filter((f) => !seen.has(f.path) && seen.add(f.path));
      onSource({ path: list[0] });
      onFiles(all);
      setAllFormats([...new Set(results.flatMap((r) => r.formats))].sort());
      setFormats(null);
      setSummary(results.length === 1 ? results[0].summary : null);
      if (results.every((r) => r.error === 'unsupported_format')) setError('docling.err.unsupported');
      else if (!all.length) setError('docling.err.no_files');
    } catch (e) { setError(e.code === 'fs_not_found' ? 'docling.err.not_found' : 'docling.err.scan'); onFiles([]); }
    setBusy(false);
  };
  const pick = async (mode) => {
    const opts = { mode: mode === 'file' ? 'files' : mode };
    const r = nativeAvailable() ? await pickNative(opts) : await pickPaths(opts);
    if (r && r.length) { setPath(r.length === 1 ? r[0] : r.join('; ')); doScan(r); }
  };
  const visible = files.filter((f) => !formats || formats.includes(f.format));
  const setSel = (f, v) => onFiles(files.map((x) => (x.path === f.path ? { ...x, selected: v } : x)));
  const setAll = (v) => onFiles(files.map((x) => ({ ...x, selected: visible.includes(x) ? v : x.selected })));

  useEffect(() => {
    if (!files.length) { setSummary(null); return undefined; }
    const my = ++seq.current;
    const id = setTimeout(async () => {
      try {
        const s = await post('/docling/summary', { files: files.map((f) => ({ ...f, selected: f.selected && (!formats || formats.includes(f.format)) })) });
        if (my === seq.current) setSummary(s);
      } catch { /* сервер недоступен */ }
    }, 250);
    return () => clearTimeout(id);
  }, [files, formats, values?.skip_existing]);

  return html`<section class="card"><h2>${t('docling.source')}</h2>
    <div class="row first">
      <button type="button" class="btn" onClick=${() => pick('file')}><${Icon} name="file" size=${14} /> ${t('docling.pick_file')}</button>
      <button type="button" class="btn" onClick=${() => pick('folder')}><${Icon} name="folder" size=${14} /> ${t('docling.pick_folder')}</button>
      <${Switch} checked=${values?.recursive ?? true} onChange=${(v) => { saveOptions({ ...values, recursive: v }); if (path) doScan(path.split('; '), v); }} label=${t('docling.recursive')} />
      <input class="input path-input" value=${path} placeholder=${t('docling.path_placeholder')} spellcheck="false" aria-label=${t('docling.path')}
        onInput=${(e) => setPath(e.target.value)} onKeyDown=${(e) => { if (e.key === 'Enter') doScan(path.split('; ')); }} />
      <button type="button" class="btn" disabled=${busy || !path} onClick=${() => doScan(path.split('; '))}>${t('docling.scan')}</button>
    </div>
    <${DropZone} mode="files" onPaths=${(paths) => { setPath(paths.length === 1 ? paths[0] : paths.join('; ')); doScan(paths); }} />
    ${error ? html`<div class="task-error" role="alert"><${Icon} name="alert" size=${16} /> ${t(error)}</div>` : null}
    ${files.length ? html`
      ${allFormats.length > 1 ? html`<div class="chips"><span class="muted">${t('docling.formats')}</span>
        ${allFormats.map((f) => html`<label class="chip"><input type="checkbox" checked=${!formats || formats.includes(f)}
          onChange=${(e) => { const cur = formats || allFormats; setFormats(e.target.checked ? [...cur, f] : cur.filter((x) => x !== f)); }} /> ${f}</label>`)}</div>` : null}
      <div class="table-wrap"><table class="table files-table">
        <thead><tr><th><input type="checkbox" aria-label=${t('docling.select_all')} checked=${visible.length > 0 && visible.every((f) => f.selected)}
            onChange=${(e) => setAll(e.target.checked)} /></th><th>${t('docling.col.name')}</th><th>${t('docling.col.format')}</th>
          <th>${t('docling.col.size')}</th><th>${t('docling.col.pages')}</th><th>${t('docling.col.state')}</th></tr></thead>
        <tbody>${visible.map((f) => html`<tr key=${f.path} class=${f.selected ? '' : 'dim'}>
          <td><input type="checkbox" checked=${f.selected} aria-label=${f.name} onChange=${(e) => setSel(f, e.target.checked)} /></td>
          <td title=${f.path}>${f.rel}</td><td>${f.format}</td><td>${formatBytes(f.size)}</td><td>${f.pages ?? '—'}</td>
          <td><span class=${`badge fs-${f.state}`}>${t(`docling.state.${f.state}`)}</span></td></tr>`)}</tbody></table></div>
      ${summary ? html`<p class="summary"><b>${tn('docling.summary.files', summary.to_process)}</b>${summary.skipped ? `, ${tn('docling.summary.skipped', summary.skipped)}` : ''},
        ${tn('docling.summary.pages', summary.pages)}${summary.unknown_pages ? ` (${t('docling.summary.unknown_pages', { n: summary.unknown_pages })})` : ''}.
        ${summary.eta_seconds ? t('docling.summary.eta', { time: formatDuration(summary.eta_seconds) }) : html`<span class="muted">${t('docling.summary.no_eta')}</span>`}</p>` : null}` : null}
  </section>`;
}
