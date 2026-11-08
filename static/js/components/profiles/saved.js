// Сохранённые профили настроек: сохранить / загрузить / перезаписать / дублировать / переименовать / удалить, экспорт и импорт .json.
import { html, useEffect, useState } from '../../lib.js';
import { toast, reportError } from '../../store.js';
import { t } from '../../i18n.js';
import { get, post, put, del } from '../../api.js';
import { Icon } from '../../icons.js';
import { formatDateTime } from '../../format.js';
import { HelpButton, Switch } from '../common.js';
import { pickPaths, nativeAvailable, pickNative } from '../filepicker.js';
import { refreshSettings } from '../../profiles-api.js';

function ProfileRow({ p, actions }) {
  const { apply, overwrite, duplicate, rename, exportFile, remove } = actions;
  return html`<tr><td><b>${p.name}</b>${p.includes_paths ? '' : html` <span class="cap">${t('profile.no_paths')}</span>`}${p.gpu ? html`<div class="muted small-text">${p.gpu}</div>` : null}</td>
    <td>${p.hardware_label || '—'}</td><td>${p.keys}</td><td class="nowrap">${formatDateTime(p.created)}</td>
    <td class="row-actions"><button type="button" class="btn small primary" onClick=${() => apply(p)}>${t('profile.load')}</button>
      <button type="button" class="btn small" title=${t('profile.overwrite_hint')} onClick=${() => overwrite(p)}>${t('profile.overwrite')}</button>
      <button type="button" class="btn small" onClick=${() => duplicate(p)}>${t('profile.duplicate')}</button>
      <button type="button" class="btn small" onClick=${() => rename(p)}>${t('profile.rename')}</button>
      <button type="button" class="btn small" onClick=${() => exportFile(p)}>${t('profile.export')}</button>
      <button type="button" class="icon-btn" aria-label=${t('common.remove')} onClick=${() => remove(p)}><${Icon} name="trash" size=${15} /></button></td></tr>`;
}

export function ProfilesCard() {
  const [list, setList] = useState([]);
  const [label, setLabel] = useState('');
  const [name, setName] = useState('');
  const [noPaths, setNoPaths] = useState(false);
  const [info, setInfo] = useState(null);
  const load = () => get('/profiles').then((r) => { setList(r.profiles); setLabel((v) => v || r.default_label); }).catch(() => {});
  useEffect(() => { load(); }, []);

  const skippedToast = (skipped) => { if (skipped.length) toast('warn', 'profile.skipped', { n: skipped.length }); };
  // выполнить действие, затем обновить список; ошибка показывается тостом
  const act = async (fn) => { try { await fn(); load(); } catch (e) { reportError(e); } };

  const save = (overwriteId) => act(async () => {
    const name_ = name.trim() || (list.find((p) => p.id === overwriteId)?.name ?? '');
    await post('/profiles', { name: name_, label, include_paths: !noPaths, overwrite_id: overwriteId });
    toast('success', 'profile.saved');
    setName('');
  });
  const actions = {
    apply: (p) => act(async () => {
      const r = await post(`/profiles/${p.id}/apply`, { include_paths: !noPaths });
      await refreshSettings();
      toast('success', 'profile.applied', { name: r.name, n: r.applied });
      skippedToast(r.skipped);
    }),
    overwrite: (p) => save(p.id),
    duplicate: (p) => act(() => post(`/profiles/${p.id}/duplicate`)),
    rename: (p) => {
      const next = window.prompt(t('profile.rename_prompt'), p.name);
      if (next && next.trim() && next !== p.name) act(() => put(`/profiles/${p.id}`, { name: next.trim(), label: p.hardware_label }));
    },
    exportFile: (p) => act(async () => {
      const r = await post(`/profiles/${p.id}/export`, { include_paths: !noPaths });
      setInfo(r);
      toast('success', 'profile.exported', { name: r.name });
    }),
    remove: (p) => { if (window.confirm(t('profile.confirm_delete', { name: p.name }))) act(() => del(`/profiles/${p.id}`)); },
  };
  const importFile = async () => {
    const opts = { mode: 'file', exts: ['json'], title: t('profile.import_pick') };
    const picked = nativeAvailable() ? await pickNative(opts) : await pickPaths(opts);
    if (!picked || !picked[0]) return;
    act(async () => {
      const res = await post('/profiles/import', { path: picked[0] });
      toast('success', 'profile.imported', { name: res.profile.name });
      skippedToast(res.skipped);
      if (res.foreign_version) toast('info', 'profile.foreign_version');
    });
  };
  const openDir = () => post('/system/open-folder', { path: info.dir }).catch(reportError);
  const columns = ['name', 'label', 'keys', 'created'];
  return html`<section class="card"><h2>${t('profile.title')} <${HelpButton} id="profiles" /></h2>
    <p class="muted small-text">${t('profile.hint')}</p>
    ${list.length ? html`<div class="table-wrap"><table class="table"><thead><tr>${columns.map((c) => html`<th>${t(`profile.col.${c}`)}</th>`)}<th></th></tr></thead>
      <tbody>${list.map((p) => html`<${ProfileRow} key=${p.id} p=${p} actions=${actions} />`)}</tbody></table></div>`
      : html`<p class="muted">${t('profile.empty')}</p>`}
    <div class="row"><input class="input" placeholder=${t('profile.name_ph')} aria-label=${t('profile.name_ph')} value=${name} onInput=${(e) => setName(e.target.value)} />
      <input class="input" placeholder=${t('profile.label_ph')} aria-label=${t('profile.label_ph')} value=${label} onInput=${(e) => setLabel(e.target.value)} />
      <button type="button" class="btn primary" disabled=${!name.trim()} onClick=${() => save(undefined)}>${t('profile.save_current')}</button>
      <button type="button" class="btn" onClick=${importFile}><${Icon} name="upload" size=${14} /> ${t('profile.import')}</button></div>
    <div class="row"><${Switch} checked=${noPaths} onChange=${setNoPaths} label=${t('profile.no_paths_switch')} /><${HelpButton} id="profile_paths" /></div>
    ${info ? html`<p class="export-done"><${Icon} name="check" size=${14} /> ${t('profile.exported_to', { path: info.path })} <button type="button" class="btn small linklike" onClick=${openDir}>${t('export.open_folder')}</button></p>` : null}
  </section>`;
}
