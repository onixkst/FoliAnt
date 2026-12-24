// Зона перетаскивания.
// pywebview: путь файла виден только Python (событие drop на документе) → он вызывает window.__foliantDrop(paths).
// Edge --app / браузер: путей нет в принципе → понятная подсказка и кнопка выбора.
import { html, useState, useRef, useEffect } from '../lib.js';
import { t } from '../i18n.js';
import { Icon } from '../icons.js';
import { pickPaths, nativeAvailable, pickNative } from './filepicker.js';

const WAIT_PATHS_MS = 2500;
let pending = null;   // зона, на которую только что бросили файлы: { onPaths, fail, at, timer }

if (!window.__foliantDrop) {
  window.__foliantDrop = (paths) => {
    const p = pending;
    pending = null;
    if (!p || Date.now() - p.at > 8000) return;
    clearTimeout(p.timer);
    if (paths && paths.length) p.onPaths(paths); else p.fail();
  };
}

export function DropZone({ onPaths, mode = 'files', exts = [] }) {
  const [over, setOver] = useState(false);
  const [hint, setHint] = useState(null);       // null | 'browser' | 'nopath'
  const alive = useRef(true);
  useEffect(() => () => { alive.current = false; }, []);

  const drop = (e) => {
    e.preventDefault(); setOver(false); setHint(null);
    if (!e.dataTransfer?.files?.length && !e.dataTransfer?.items?.length) return;
    const inApp = Boolean(window.pywebview);
    if (!inApp) { setHint('browser'); return; }
    const fail = () => alive.current && setHint('nopath');
    clearTimeout(pending?.timer);
    pending = { onPaths, fail, at: Date.now(), timer: setTimeout(() => { pending = null; fail(); }, WAIT_PATHS_MS) };
  };
  const browse = async () => {
    const r = nativeAvailable() ? await pickNative({ mode, exts }) : await pickPaths({ mode, exts });
    if (r) { setHint(null); onPaths(r); }
  };
  return html`<div class=${`dropzone${over ? ' over' : ''}`}
      onDragOver=${(e) => { e.preventDefault(); setOver(true); }} onDragLeave=${() => setOver(false)} onDrop=${drop}>
    <${Icon} name="upload" size=${22} />
    <p>${t('dnd.title')}</p>
    <button type="button" class="btn" onClick=${browse}>${t('dnd.browse')}</button>
    ${hint ? html`<p class="muted" role="status">${t(hint === 'browser' ? 'dnd.unavailable' : 'dnd.nopath')}</p>` : null}
  </div>`;
}
