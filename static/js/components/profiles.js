// Профили настроек (п. 12 ТЗ): список, сохранить / загрузить / дублировать / переименовать / удалить, экспорт и импорт .json.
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
  return html`<div class="banner info profile-suggest" role="status"><${Icon} name="info" size=${16} /> <span>${t('profile.suggest', { gpu: s.gpu })}</span>
    <button type="button" class="btn small primary" onClick=${create}>${t('profile.suggest_create')}</button>
    <button type="button" class="btn small" onClick=${dismiss}>${t('profile.suggest_dismiss')}</button></div>`;
}
