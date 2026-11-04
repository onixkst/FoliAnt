// Установка Docling: чек-лист (п. 6.1 ТЗ), пробная офлайн-инициализация, пути.
import { html, useState, useEffect } from '../../lib.js';
import { useStore, toast } from '../../store.js';
import { t, has } from '../../i18n.js';
import { post } from '../../api.js';
import { Icon } from '../../icons.js';
import { HelpButton, Switch } from '../common.js';
import { pickPaths, nativeAvailable, pickNative } from '../filepicker.js';
import { loadStatus, loadOptions, savePath } from '../../docling-api.js';
import { saveSetting } from '../../models-api.js';

const MARK = { ok: 'check', warn: 'alert', fail: 'x' };

function itemTitle(i) {
  const [base, sub] = i.id.split(':');
  return has(`docling.check.${base}`) ? t(`docling.check.${base}`, { engine: sub || '' }) : i.id;
}

function itemValue(i) {
  const v = i.value;
  if (v === null || v === undefined) return '';
  if (Array.isArray(v)) return v.length > 6 ? `${v.slice(0, 6).join(', ')} … (${v.length})` : v.join(', ');
  if (typeof v === 'object') return JSON.stringify(v);
  return String(v);
}

function PathRow({ label, helpId, value, mode, onPick, onSet, placeholder }) {
  const [draft, setDraft] = useState(null);
  const commit = () => { if (draft !== null) { onSet(draft.trim()); setDraft(null); } };
  const browse = async () => {
    const r = nativeAvailable() ? await pickNative({ mode }) : await pickPaths({ mode, ...(onPick || {}) });
    if (r && r[0]) onSet(r[0]);
  };
  return html`<div class="path-row"><label>${label} ${helpId ? html`<${HelpButton} id=${helpId} />` : null}</label>
    <div class="path-control"><input class="input" value=${draft ?? value ?? ''} placeholder=${placeholder} spellcheck="false"
      onInput=${(e) => setDraft(e.target.value)} onBlur=${commit} onKeyDown=${(e) => { if (e.key === 'Enter') commit(); }} />
      <button type="button" class="btn small" onClick=${browse}>${t('docling.browse')}</button></div></div>`;
}

export function InstallCard() {
  const dc = useStore((s) => s.docling);
  const settings = useStore((s) => s.settings);
  const [busy, setBusy] = useState(null);
  const [trial, setTrial] = useState(null);
  const [error, setError] = useState(null);
  const status = dc?.status;
  const items = status?.last_check?.items || [];

  const runCheck = async () => {
    setBusy('check'); setError(null);
    try { await post('/docling/check'); await Promise.all([loadStatus(), loadOptions()]); }
    catch (e) { setError(e.detail?.message || e.message); await loadStatus().catch(() => {}); }
    setBusy(null);
  };
  const runTrial = async () => {
    setBusy('trial'); setTrial(null); setError(null);
    try { setTrial(await post('/docling/trial')); } catch (e) { setError(e.detail?.message || e.message); }
    setBusy(null);
  };
  useEffect(() => { loadStatus().then((s) => { if (s.python && !s.last_check) runCheck(); }).catch(() => {}); }, []);

  return html`<section class="card"><h2>${t('docling.install')}</h2>
    <div class="conn-row">
      <span class=${`dot ${status?.python ? 'ok' : 'err'}`} aria-hidden="true"></span>
      <b>${status?.python ? t('docling.python_found') : t(`docling.python_${status?.python_source || 'missing'}`)}</b>
      <span class="muted mono">${status?.python || ''}</span>
      ${status?.python_source === 'auto' ? html`<span class="muted">(${t('docling.autodetected')})</span>` : null}
      <span class="spacer"></span>
      <button type="button" class="btn" disabled=${busy || !status?.python} onClick=${runCheck}><${Icon} name="retry" size=${14} /> ${busy === 'check' ? t('docling.checking') : t('docling.check')}</button>
      <button type="button" class="btn" disabled=${busy || !status?.python} onClick=${runTrial}>${busy === 'trial' ? t('docling.trial_running') : t('docling.trial')}</button>
      <${HelpButton} id="docling_check" />
    </div>
    ${busy ? html`<p class="muted">${t('docling.first_start_hint')}</p>` : null}
    ${error ? html`<div class="task-error" role="alert"><${Icon} name="alert" size=${16} /> ${error}</div>` : null}
    ${items.length ? html`<ul class="check-list">${items.map((i) => html`<li key=${i.id} class=${`check-item st-${i.status}`}>
      <span class=${`mark mk-${i.status}`}><${Icon} name=${MARK[i.status]} size=${14} /></span>
      <div><b>${itemTitle(i)}</b> <span class="muted mono">${itemValue(i)}</span>
        ${i.status !== 'ok' && has(`docling.hint.${i.id.split(':')[0]}`) ? html`<div class="muted">${t(`docling.hint.${i.id.split(':')[0]}`, { missing: (i.data?.missing || []).join(', ') })}</div>` : null}
        ${i.data?.langs ? html`<div class="muted small-text">${t('docling.ocr_langs')}: ${i.data.langs.join(', ')}</div>` : null}
      </div></li>`)}</ul>` : null}
    ${trial ? html`<div class=${`task-error${trial.ok ? ' ok-box' : ''}`} role="status"><${Icon} name=${trial.ok ? 'check' : 'alert'} size=${16} />
      ${trial.ok ? t('docling.trial_ok', { s: trial.seconds }) : t('docling.trial_fail', { error: trial.error })}
      ${!trial.ok && trial.offline ? html`<div class="muted">${t('docling.trial_offline_hint')}</div>` : null}</div>` : null}
    <div class="paths">
      <${PathRow} label=${t('setting.docling.python')} value=${settings['docling.python']} mode="file" placeholder=${t('docling.auto_placeholder')}
        onSet=${(v) => savePath('docling.python', v)} />
      <${PathRow} label=${t('setting.docling.artifacts_path')} helpId="docling_models" value=${settings['docling.artifacts_path']} mode="folder"
        placeholder=${status?.artifacts_path || t('docling.auto_placeholder')} onSet=${(v) => savePath('docling.artifacts_path', v)} />
      <${PathRow} label=${t('setting.docling.output_dir')} value=${settings['docling.output_dir']} mode="folder"
        placeholder=${status?.output_dir || ''} onSet=${(v) => savePath('docling.output_dir', v)} />
      <div class="row"><${Switch} checked=${settings['docling.offline']} onChange=${(v) => saveSetting('docling.offline', v).then(loadStatus)} label=${t('setting.docling.offline')} />
        <${HelpButton} id="docling_offline" /></div>
    </div>
  </section>`;
}
