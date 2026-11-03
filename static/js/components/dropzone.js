// Зона перетаскивания. Полный путь файла доступен только в pywebview (pywebviewFullPath); в браузере — подсказка.
import { html, useState } from '../lib.js';
import { t } from '../i18n.js';
import { Icon } from '../icons.js';
import { pickPaths, nativeAvailable, pickNative } from './filepicker.js';

export function DropZone({ onPaths, mode = 'files', exts = [] }) {
  const [over, setOver] = useState(false);
  const [hint, setHint] = useState(false);
  const drop = (e) => {
    e.preventDefault(); setOver(false);
    const paths = [...(e.dataTransfer?.files || [])].map((f) => f.pywebviewFullPath || f.path).filter(Boolean);
    if (paths.length) { setHint(false); onPaths(paths); } else setHint(true);
  };
  const browse = async () => {
    const r = nativeAvailable() ? await pickNative({ mode, exts }) : await pickPaths({ mode, exts });
    if (r) onPaths(r);
  };
  return html`<div class=${`dropzone${over ? ' over' : ''}`}
      onDragOver=${(e) => { e.preventDefault(); setOver(true); }} onDragLeave=${() => setOver(false)} onDrop=${drop}>
    <${Icon} name="upload" size=${22} />
    <p>${t('dnd.title')}</p>
    <button type="button" class="btn" onClick=${browse}>${t('dnd.browse')}</button>
    ${hint ? html`<p class="muted" role="status">${t('dnd.unavailable')}</p>` : null}
  </div>`;
}
