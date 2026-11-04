// Диагностика (п. 12 ТЗ): отчёт об окружении без содержимого документов — скопировать или сохранить файлом.
import { html, useState } from '../lib.js';
import { t } from '../i18n.js';
import { get, post } from '../api.js';
import { toast } from '../store.js';
import { CopyButton, HelpButton } from './common.js';

export function DiagnosticsCard() {
  const [text, setText] = useState('');
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState(null);
  const build = async () => {
    setBusy(true);
    try { const r = await get('/diagnostics/report'); setText(r.text); return r.text; }
    catch (e) { toast('error', 'toast.command_failed', { reason: e.detail?.message || e.message }); return ''; }
    finally { setBusy(false); }
  };
  const save = async () => {
    try { const r = await post('/diagnostics/save'); setSaved(r); } catch (e) { toast('error', 'toast.command_failed', { reason: e.detail?.message || e.message }); }
  };
  return html`<section class="card"><h2>${t('diag.title')} <${HelpButton} id="diagnostics" /></h2>
    <p class="muted small-text">${t('diag.hint')}</p>
    <div class="row first"><${CopyButton} text=${async () => text || build()} label=${t('diag.copy')} />
      <button type="button" class="btn" disabled=${busy} onClick=${build}>${t('diag.show')}</button>
      <button type="button" class="btn" onClick=${save}>${t('diag.save')}</button>
      ${saved ? html`<span class="muted small-text">${t('diag.saved', { path: saved.path })}</span>` : null}</div>
    ${text ? html`<pre class="mono-box tall" tabindex="0" aria-label=${t('diag.title')}>${text}</pre>` : null}
  </section>`;
}
