// Экспорт результата (п. 10 ТЗ): Markdown и Excel в папку экспорта, копирование Markdown в буфер, открыть папку.
import { html, useState } from '../lib.js';
import { t } from '../i18n.js';
import { get, post } from '../api.js';
import { toast } from '../store.js';
import { Icon } from '../icons.js';
import { CopyButton } from './common.js';

export function ExportBar({ id, disabled }) {
  const [done, setDone] = useState(null);
  const [busy, setBusy] = useState(false);
  const run = async (format) => {
    setBusy(true);
    try { setDone(await post(`/export/${id}`, { format })); }
    catch (e) { toast('error', 'toast.command_failed', { reason: e.detail?.message || e.message }); }
    setBusy(false);
  };
  const open = () => post('/system/open-folder', { path: done.dir }).catch((e) => toast('error', 'toast.command_failed', { reason: e.detail?.message || e.message }));
  return html`<div class="export-bar">
    <button type="button" class="btn small" disabled=${disabled || busy} onClick=${() => run('md')}><${Icon} name="download" size=${14} /> ${t('export.md')}</button>
    <button type="button" class="btn small" disabled=${disabled || busy} onClick=${() => run('xlsx')}><${Icon} name="download" size=${14} /> ${t('export.xlsx')}</button>
    <${CopyButton} text=${async () => (await get(`/export/${id}/markdown`)).text} label=${t('export.copy_md')} async=${true} />
    ${done ? html`<span class="export-done" role="status"><${Icon} name="check" size=${14} /> ${t('export.saved', { name: done.name })}
      <button type="button" class="btn small linklike" onClick=${open}>${t('export.open_folder')}</button>
      <a class="btn small linklike" href=${`/api/export/file/${encodeURIComponent(done.name)}`} download=${done.name}>${t('export.download')}</a></span>` : null}
  </div>`;
}
