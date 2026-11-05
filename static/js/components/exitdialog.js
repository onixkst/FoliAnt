// Выход из программы: «закрыть полностью» или «только окно» (программа и задачи работают в фоне, окно можно вернуть).
import { html, useState, useEffect } from '../lib.js';
import { useStore, setState, state } from '../store.js';
import { t, tn } from '../i18n.js';
import { get, post, put } from '../api.js';
import { Icon } from '../icons.js';
import { taskTitle } from '../events.js';

export const nativeExit = () => Boolean(window.pywebview && window.pywebview.api && window.pywebview.api.exit);

export function openExitDialog() { setState({ exitDialog: true }); }

// Слушаем запрос из pywebview: пользователь нажал × окна (Python отменил закрытие и просит показать диалог).
export function installExitRequestListener() {
  window.addEventListener('foliant-exit-request', openExitDialog);
}

async function perform(action, remember) {
  if (remember) {
    const value = action === 'quit' ? 'quit' : 'background';
    setState({ settings: { ...state.settings, 'app.close_action': value } });
    try { await put('/settings', { values: { 'app.close_action': value } }); } catch { /* не критично */ }
  }
  let closed = false;
  try {
    if (nativeExit()) { await window.pywebview.api.exit(action); closed = true; }
    else { const r = await post('/app/exit', { action }); closed = Boolean(r.closed); }
  } catch { /* сервер мог уже остановиться — это нормально для quit */ }
  setState({ exitDialog: false, exited: action === 'quit' ? 'quit' : 'background', exitClosed: closed });
  if (action === 'quit') window.dispatchEvent(new CustomEvent('foliant-stop-events'));
  // вкладку можно закрыть скриптом только если её открыли скриптом; иначе браузер ругается в консоль
  if (!closed && (window.opener || history.length <= 1)) { try { window.close(); } catch { /* нельзя */ } }
}

export function ExitDialog() {
  const open = useStore((s) => s.exitDialog);
  useStore((s) => s.rev);
  const [info, setInfo] = useState(null);
  const [remember, setRemember] = useState(false);
  useEffect(() => {
    if (!open) return undefined;
    get('/app/state').then(setInfo).catch(() => setInfo({ active_tasks: [], can_close_window: false }));
    const onKey = (e) => { if (e.key === 'Escape') setState({ exitDialog: false }); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open]);
  if (!open) return null;
  const tasks = (info?.active_tasks || []).map((x) => state.tasks[x.id] ? taskTitle(state.tasks[x.id]) : x.title);
  const canClose = nativeExit() || info?.can_close_window;
  return html`<div class="modal-backdrop" onMouseDown=${(e) => { if (e.target === e.currentTarget) setState({ exitDialog: false }); }}>
    <div class="modal exit-dialog" role="dialog" aria-modal="true" aria-label=${t('exit.title')}>
      <header class="modal-head"><h2>${t('exit.title')}</h2>
        <button type="button" class="icon-btn" aria-label=${t('common.close')} onClick=${() => setState({ exitDialog: false })}><${Icon} name="x" /></button></header>
      <div class="exit-body">
        ${tasks.length ? html`<div class="warn-item lvl-warn"><${Icon} name="alert" size=${16} />
          <div><b>${tn('exit.tasks_running', tasks.length)}</b><div>${tasks.join(', ')}</div>
            <div class="muted">${t('exit.tasks_hint')}</div></div></div>` : null}
        <button type="button" class="exit-choice" autofocus onClick=${() => perform('quit', remember)}>
          <${Icon} name="power" size=${22} /><span><b>${t('exit.quit')}</b><span class="muted">${t('exit.quit.desc')}</span></span></button>
        <button type="button" class="exit-choice" onClick=${() => perform('close_window', remember)}>
          <${Icon} name="window" size=${22} /><span><b>${t('exit.background')}</b>
            <span class="muted">${canClose ? t('exit.background.desc') : t('exit.background.desc_tab')}</span></span></button>
        <label class="chip"><input type="checkbox" checked=${remember} onChange=${(e) => setRemember(e.target.checked)} /> ${t('exit.remember')}</label>
      </div>
      <footer class="modal-foot"><span class="spacer"></span>
        <button type="button" class="btn" onClick=${() => setState({ exitDialog: false })}>${t('common.cancel')}</button></footer>
    </div></div>`;
}

export function ExitScreen() {
  const exited = useStore((s) => s.exited);
  const closed = useStore((s) => s.exitClosed);
  useStore((s) => s.rev);
  if (!exited) return null;
  return html`<div class="exit-screen" role="alertdialog" aria-live="assertive">
    <div class="card exit-card"><${Icon} name=${exited === 'quit' ? 'power' : 'window'} size=${36} />
      <h2>${exited === 'quit' ? t('exit.done.quit.title') : t('exit.done.background.title')}</h2>
      <p>${exited === 'quit' ? t('exit.done.quit.text') : t(closed ? 'exit.done.background.text' : 'exit.done.background.text_tab')}</p>
    </div></div>`;
}
