// Профили настроек: список, сохранить / загрузить / дублировать / переименовать / удалить, экспорт и импорт .json.
import { html, useEffect, useState } from '../lib.js';
import { state, setState, toast } from '../store.js';
import { t } from '../i18n.js';
import { get, post, put, del } from '../api.js';
import { Icon } from '../icons.js';
import { formatDateTime } from '../format.js';
import { HelpButton, Switch } from './common.js';
import { pickPaths, nativeAvailable, pickNative } from './filepicker.js';

const fail = (e) => toast('error', 'toast.command_failed', { reason: e.detail?.message || e.message });

async function refreshSettings() {
  const s = await get('/settings');
  setState({ settings: s.values });
}

const SUMMARY_KEYS = ['num_ctx', 'window_size', 'overlap', 'parallel', 'final_num_predict', 'top_k', 'hybrid_top_k', 'kv_cache', 'keep_alive',
  'embed_batch', 'docling_threads', 'portion_pages', 'keep_warm_min', 'unload_models', 'unload_ollama_for_docling'];
const hwName = (p) => t('hwp.name', { vram: p.vram_gb, ram: p.ram_gb });

// Готовые профили под сочетания VRAM + ОЗУ: накладываются на текущие настройки, пути и документы не затрагиваются.
export function HardwareProfilesCard() {
  const [data, setData] = useState(null);
  const [open, setOpen] = useState(null);
  useEffect(() => { get('/hardware-profiles').then(setData).catch(() => {}); }, []);
  if (!data) return null;
  const { detected } = data;
  const apply = async (p) => {
    if (!window.confirm(t('hwp.confirm', { name: hwName(p) }))) return;
    try {
      const r = await post(`/hardware-profiles/${encodeURIComponent(p.id)}/apply`, {});
      await refreshSettings();
      toast('success', 'hwp.applied', { name: hwName(p), n: r.applied.length });
    } catch (e) { fail(e); }
  };
  const fmt = (k, v) => (typeof v === 'boolean' ? t(v ? 'common.yes' : 'common.no') : v);
  return html`<section class="card"><h2>${t('hwp.title')} <${HelpButton} id="hardware_profiles" /></h2>
    <p class="muted small-text">${t('hwp.hint')}</p>
    <p>${detected.vram_gb ? t('hwp.detected', { vram: detected.vram_gb, ram: detected.ram_gb }) : t('hwp.detected_ram_only', { ram: detected.ram_gb })}
      ${detected.recommended ? html` · <b>${t('hwp.recommended_is', { name: hwName(data.profiles.find((p) => p.id === detected.recommended)) })}</b>` : null}</p>
    <div class="table-wrap"><table class="table"><thead><tr><th>${t('hwp.col.profile')}</th><th>num_ctx</th><th>${t('hwp.col.window')}</th><th>${t('hwp.col.parallel')}</th>
      <th>${t('hwp.col.search')}</th><th>${t('hwp.col.docling')}</th><th></th></tr></thead>
      <tbody>${data.profiles.map((p) => html`<tr key=${p.id} class=${p.id === detected.recommended ? 'row-flag' : ''}>
        <td><b>${hwName(p)}</b>${p.id === detected.recommended ? html` <span class="cap flag-ok">${t('hwp.recommended')}</span>` : null}</td>
        <td>${p.summary.num_ctx}</td><td>${p.summary.window_size}</td><td>${p.summary.parallel}</td><td>${p.summary.top_k} / ${p.summary.hybrid_top_k}</td>
        <td>${t('hwp.docling_cell', { threads: p.summary.docling_threads, pages: p.summary.portion_pages })}</td>
        <td class="row-actions"><button type="button" class="btn small primary" onClick=${() => apply(p)}>${t('hwp.apply')}</button>
          <button type="button" class="btn small" aria-expanded=${open === p.id} onClick=${() => setOpen(open === p.id ? null : p.id)}>${t('hwp.details')}</button></td></tr>
        ${open === p.id ? html`<tr key=${`${p.id}-d`}><td colspan="7"><dl class="kv">${SUMMARY_KEYS.map((k) => html`<dt key=${`t${k}`}>${t(`hwp.k.${k}`)}</dt><dd key=${`d${k}`}>${fmt(k, p.summary[k])}</dd>`)}</dl></td></tr>` : null}`)}</tbody></table></div>
  </section>`;
}

export function ProfilesCard() {
  const [list, setList] = useState([]);
  const [label, setLabel] = useState('');
  const [name, setName] = useState('');
  const [noPaths, setNoPaths] = useState(false);
  const [info, setInfo] = useState(null);
  const load = () => get('/profiles').then((r) => { setList(r.profiles); setLabel((v) => v || r.default_label); }).catch(() => {});
  useEffect(() => { load(); }, []);

  const save = async (overwriteId) => {
    try { await post('/profiles', { name: name.trim() || (list.find((p) => p.id === overwriteId)?.name ?? ''), label, include_paths: !noPaths, overwrite_id: overwriteId }); toast('success', 'profile.saved'); setName(''); load(); }
    catch (e) { fail(e); }
  };
  const apply = async (p) => {
    try {
      const r = await post(`/profiles/${p.id}/apply`, { include_paths: !noPaths });
      await refreshSettings();
      toast('success', 'profile.applied', { name: r.name, n: r.applied });
      if (r.skipped.length) toast('warn', 'profile.skipped', { n: r.skipped.length });
    } catch (e) { fail(e); }
  };
  const act = async (fn) => { try { await fn(); load(); } catch (e) { fail(e); } };
  const rename = (p) => {
    const nm = window.prompt(t('profile.rename_prompt'), p.name);
    if (nm && nm.trim() && nm !== p.name) act(() => put(`/profiles/${p.id}`, { name: nm.trim(), label: p.hardware_label }));
  };
  const exportFile = async (p) => {
    try { const r = await post(`/profiles/${p.id}/export`, { include_paths: !noPaths }); setInfo(r); toast('success', 'profile.exported', { name: r.name }); }
    catch (e) { fail(e); }
  };
  const importFile = async () => {
    const opts = { mode: 'file', exts: ['json'], title: t('profile.import_pick') };
    const r = nativeAvailable() ? await pickNative(opts) : await pickPaths(opts);
    if (!r || !r[0]) return;
    try {
      const res = await post('/profiles/import', { path: r[0] });
      toast('success', 'profile.imported', { name: res.profile.name });
      if (res.skipped.length) toast('warn', 'profile.skipped', { n: res.skipped.length });
      if (res.foreign_version) toast('info', 'profile.foreign_version');
      load();
    } catch (e) { fail(e); }
  };
  const openDir = () => post('/system/open-folder', { path: info.dir }).catch(fail);
  return html`<section class="card"><h2>${t('profile.title')} <${HelpButton} id="profiles" /></h2>
    <p class="muted small-text">${t('profile.hint')}</p>
    ${list.length ? html`<div class="table-wrap"><table class="table"><thead><tr><th>${t('profile.col.name')}</th><th>${t('profile.col.label')}</th><th>${t('profile.col.keys')}</th><th>${t('profile.col.created')}</th><th></th></tr></thead>
      <tbody>${list.map((p) => html`<tr key=${p.id}><td><b>${p.name}</b>${p.includes_paths ? '' : html` <span class="cap">${t('profile.no_paths')}</span>`}${p.gpu ? html`<div class="muted small-text">${p.gpu}</div>` : null}</td>
        <td>${p.hardware_label || '—'}</td><td>${p.keys}</td><td class="nowrap">${formatDateTime(p.created)}</td>
        <td class="row-actions"><button type="button" class="btn small primary" onClick=${() => apply(p)}>${t('profile.load')}</button>
          <button type="button" class="btn small" title=${t('profile.overwrite_hint')} onClick=${() => save(p.id)}>${t('profile.overwrite')}</button>
          <button type="button" class="btn small" onClick=${() => act(() => post(`/profiles/${p.id}/duplicate`))}>${t('profile.duplicate')}</button>
          <button type="button" class="btn small" onClick=${() => rename(p)}>${t('profile.rename')}</button>
          <button type="button" class="btn small" onClick=${() => exportFile(p)}>${t('profile.export')}</button>
          <button type="button" class="icon-btn" aria-label=${t('common.remove')} onClick=${() => window.confirm(t('profile.confirm_delete', { name: p.name })) && act(() => del(`/profiles/${p.id}`))}><${Icon} name="trash" size=${15} /></button></td></tr>`)}</tbody></table></div>`
      : html`<p class="muted">${t('profile.empty')}</p>`}
    <div class="row"><input class="input" placeholder=${t('profile.name_ph')} aria-label=${t('profile.name_ph')} value=${name} onInput=${(e) => setName(e.target.value)} />
      <input class="input" placeholder=${t('profile.label_ph')} aria-label=${t('profile.label_ph')} value=${label} onInput=${(e) => setLabel(e.target.value)} />
      <button type="button" class="btn primary" disabled=${!name.trim()} onClick=${() => save(undefined)}>${t('profile.save_current')}</button>
      <button type="button" class="btn" onClick=${importFile}><${Icon} name="upload" size=${14} /> ${t('profile.import')}</button></div>
    <div class="row"><${Switch} checked=${noPaths} onChange=${setNoPaths} label=${t('profile.no_paths_switch')} /><${HelpButton} id="profile_paths" /></div>
    ${info ? html`<p class="export-done"><${Icon} name="check" size=${14} /> ${t('profile.exported_to', { path: info.path })} <button type="button" class="btn small linklike" onClick=${openDir}>${t('export.open_folder')}</button></p>` : null}
  </section>`;
}

// Первый запуск: «обнаружена видеокарта X, создать профиль под неё»
export function ProfileSuggestion() {
  const [s, setS] = useState(null);
  useEffect(() => { get('/profiles/suggest').then(setS).catch(() => {}); }, []);
  if (!s || !s.suggest) return null;
  const create = async () => {
    try { await post('/profiles', { name: s.name, label: s.label }); toast('success', 'profile.saved'); setS(null); } catch (e) { fail(e); }
  };
  const dismiss = () => { post('/profiles/suggest/dismiss').catch(() => {}); setS(null); };
  const hw = s.hardware && s.hardware.recommended ? s.hardware : null;
  const applyHw = async () => {
    try { await post(`/hardware-profiles/${encodeURIComponent(hw.recommended)}/apply`, {}); await refreshSettings(); toast('success', 'hwp.applied_short'); dismiss(); } catch (e) { fail(e); }
  };
  return html`<div class="banner info profile-suggest" role="status"><${Icon} name="info" size=${16} /> <span>${t('profile.suggest', { gpu: s.gpu })}</span>
    ${hw ? html`<span>${t('hwp.suggest', { vram: hw.vram_gb, ram: hw.ram_gb })}</span><button type="button" class="btn small primary" onClick=${applyHw}>${t('hwp.suggest_apply')}</button>` : null}
    <button type="button" class="btn small primary" onClick=${create}>${t('profile.suggest_create')}</button>
    <button type="button" class="btn small" onClick=${dismiss}>${t('profile.suggest_dismiss')}</button></div>`;
}
