// Шаблоны вопросов: список с поиском, применить / запустить, сохранить текущий вопрос с настройками и промптами.
import { html, useEffect, useState } from '../lib.js';
import { state, setState, toast, useStore } from '../store.js';
import { t, has } from '../i18n.js';
import { get, post, del } from '../api.js';
import { Icon } from '../icons.js';
import { HelpButton } from './common.js';

const label = (tpl, part) => (tpl.builtin_key && has(`tpl.${tpl.builtin_key}.${part}`) ? t(`tpl.${tpl.builtin_key}.${part}`) : tpl[part === 'name' ? 'name' : 'question']);

// Набор: запущенные из шаблонов поиски, их состояние и общий отчёт (.xlsx) после завершения всех.
function BatchStatus({ batch, onClose }) {
  const tasks = useStore((s) => s.tasks);
  const ids = batch.started.map((x) => x.task_id);
  const done = ids.filter((id) => ['done', 'failed', 'canceled', 'interrupted'].includes(tasks[id]?.state)).length;
  const exportAll = async () => {
    try { const r = await post('/history/export', { ids }); toast('success', 'history.exported', { name: r.name, n: r.runs }); }
    catch (e) { toast('error', 'toast.command_failed', { reason: e.detail?.message || e.message }); }
  };
  return html`<div class="batch-status banner info"><b>${t('tpl.batch_progress', { done, total: ids.length })}</b>
    ${batch.failed.length ? html` · <span class="err-text">${t('tpl.batch_failed', { n: batch.failed.length })}</span>` : null}
    <span class="spacer"></span><a href="#/history">${t('nav.history')}</a>
    <button type="button" class="btn small" disabled=${done < ids.length} onClick=${exportAll}>${t('tpl.batch_export')}</button>
    <button type="button" class="icon-btn" aria-label=${t('common.close')} onClick=${onClose}><${Icon} name="x" size=${14} /></button></div>`;
}

export function TemplatesCard({ question, mode, so, rag, params, targets = [], onApplied, onRun }) {
  const [picked, setPicked] = useState(new Set());
  const [batch, setBatch] = useState(null);
  const [list, setList] = useState([]);
  const [q, setQ] = useState('');
  const [open, setOpen] = useState(false);
  const [name, setName] = useState('');
  const load = () => get(`/templates${q ? `?q=${encodeURIComponent(q)}` : ''}`).then((r) => setList(r.templates)).catch(() => {});
  useEffect(() => { if (open) { const timer = setTimeout(load, q ? 250 : 0); return () => clearTimeout(timer); } return undefined; }, [open, q]);

  const apply = async (tpl, run) => {
    try {
      const r = await post(`/templates/${tpl.id}/use`);
      setState({ settings: { ...state.settings, ...r.values } });
      onApplied(label(tpl, 'question'));
      if (run) onRun();
    } catch (e) { toast('error', 'toast.command_failed', { reason: e.detail?.message || e.message }); }
  };
  const togglePick = (id) => { const n = new Set(picked); if (n.has(id)) n.delete(id); else n.add(id); setPicked(n); };
  const runBatch = async () => {
    try {
      setBatch(await post('/templates/batch', { ids: [...picked], targets }));
      setPicked(new Set());
    } catch (e) { toast('error', 'toast.command_failed', { reason: e.detail?.message || e.message }); }
  };
  const save = async () => {
    const { prompts, ...scan } = so;
    try {
      await post('/templates', { name: name.trim(), question, settings: { mode, scan, rag, params }, prompts: prompts || {} });
      toast('success', 'tpl.saved');
      setName('');
      load();
    } catch (e) { toast('error', 'toast.command_failed', { reason: e.detail?.message || e.message }); }
  };
  const remove = async (tpl) => {
    if (!window.confirm(t('tpl.confirm_delete', { name: tpl.name }))) return;
    try { await del(`/templates/${tpl.id}`); load(); } catch (e) { toast('error', 'toast.command_failed', { reason: e.detail?.message || e.message }); }
  };
  return html`<section class="card"><details open=${open} onToggle=${(e) => setOpen(e.target.open)}>
    <summary class="tpl-summary"><b>${t('tpl.title')}</b> <span class="muted small-text">${t('tpl.hint')}</span></summary>
    <div class="toolbar"><input type="search" class="input" placeholder=${t('tpl.search')} aria-label=${t('tpl.search')} value=${q} onInput=${(e) => setQ(e.target.value)} />
      <${HelpButton} id="templates" /></div>
    ${batch ? html`<${BatchStatus} batch=${batch} onClose=${() => setBatch(null)} />` : null}
    <ul class="tpl-list">${list.map((tpl) => html`<li class="tpl-row" key=${tpl.id}>
        <input type="checkbox" checked=${picked.has(tpl.id)} aria-label=${t('tpl.pick')} onChange=${() => togglePick(tpl.id)} />
        <div class="tpl-text"><b>${label(tpl, 'name')}</b>${tpl.settings.mode ? html` <span class="cap">${t(`search.mode.${tpl.settings.mode}`)}</span>` : null}
          ${tpl.prompts && Object.keys(tpl.prompts).length ? html` <span class="cap flag-ok">${t('search.prompt_custom')}</span>` : null}
          <div class="muted small-text tpl-q">${label(tpl, 'question')}</div></div>
        <div class="row-actions"><button type="button" class="btn small" onClick=${() => apply(tpl, false)}>${t('tpl.apply')}</button>
          <button type="button" class="btn small primary" onClick=${() => apply(tpl, true)}>${t('tpl.run')}</button>
          ${tpl.builtin ? null : html`<button type="button" class="icon-btn" aria-label=${t('common.remove')} onClick=${() => remove(tpl)}><${Icon} name="trash" size=${15} /></button>`}</div></li>`)}</ul>
    ${picked.size ? html`<div class="row"><button type="button" class="btn primary" disabled=${!targets.length} title=${targets.length ? '' : t('tpl.batch_need_targets')}
      onClick=${runBatch}>${t('tpl.batch_run', { n: picked.size })}</button><span class="muted small-text">${t('tpl.batch_hint')}</span></div>` : null}
    ${list.length === 0 ? html`<p class="muted">${t('tpl.empty')}</p>` : null}
    <div class="row"><input class="input" placeholder=${t('tpl.name_ph')} aria-label=${t('tpl.name_ph')} value=${name} onInput=${(e) => setName(e.target.value)} />
      <button type="button" class="btn" disabled=${!name.trim() || !question.trim()} onClick=${save}>${t('tpl.save_current')}</button>
      <span class="muted small-text">${t('tpl.save_hint')}</span></div>
  </details></section>`;
}
