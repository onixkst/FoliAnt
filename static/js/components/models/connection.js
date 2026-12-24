// Подключение к Ollama: состояние, запуск/остановка, обновление списка.
import { html } from '../../lib.js';
import { t } from '../../i18n.js';
import { post } from '../../api.js';
import { Icon } from '../../icons.js';
import { loadModels, startOllama } from '../../models-api.js';

const refresh = () => loadModels().catch(() => {});
const stop = async () => { await post('/ollama/stop'); refresh(); };

export function ConnectionCard({ status }) {
  const o = status || { state: 'unknown' };
  const dotClass = o.state === 'unknown' ? '' : o.state === 'connected' ? 'ok' : 'err';
  return html`<section class="card"><h2>${t('models.connection')}</h2>
    <div class="conn-row">
      <span class=${`dot ${dotClass}`} aria-hidden="true"></span>
      <b>${t(`models.state.${o.state}`, { version: o.version })}</b>
      <span class="muted mono">${o.url || ''}</span>
      <span class="spacer"></span>
      ${o.state !== 'connected' && o.can_start ? html`<button type="button" class="btn primary" onClick=${startOllama}><${Icon} name="play" size=${14} /> ${t('models.start')}</button>` : null}
      ${o.started_by_app ? html`<button type="button" class="btn" onClick=${stop}>${t('models.stop')}</button>` : null}
      <button type="button" class="btn" onClick=${refresh}><${Icon} name="retry" size=${14} /> ${t('models.refresh')}</button>
    </div>
    ${o.state === 'not_found' ? html`<p class="muted">${t('models.not_found_hint')} <a href="#/settings">${t('nav.settings')}</a></p>` : null}
    ${o.state === 'down' ? html`<p class="muted">${t('models.down_hint')}</p>` : null}
    ${o.started_by_app ? html`<p class="muted">${t('models.started_by_app')}</p>` : null}
  </section>`;
}
