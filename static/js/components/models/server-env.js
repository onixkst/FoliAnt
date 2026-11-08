// Переменные сервера Ollama: редактируются, если сервер запускает программа; иначе показываются обнаруженные значения.
import { html, useEffect, useState } from '../../lib.js';
import { useStore } from '../../store.js';
import { t } from '../../i18n.js';
import { get } from '../../api.js';
import { HelpButton } from '../common.js';
import { saveSetting } from '../../models-api.js';

// [переменная окружения, идентификатор справки]
const SERVER_ENV = [
  ['OLLAMA_FLASH_ATTENTION', 'flash_attention'], ['OLLAMA_KV_CACHE_TYPE', 'kv_cache_type'], ['OLLAMA_NUM_PARALLEL', 'num_parallel'],
  ['OLLAMA_MAX_LOADED_MODELS', 'max_loaded_models'], ['OLLAMA_MODELS', 'models_dir'],
];
const KV_TYPES = ['f16', 'q8_0', 'q4_0'];

function OwnEnvForm({ env, spec, onSet }) {
  return html`<p class="muted">${t('models.server_env.own')}</p>
    <div class="form-grid two">${SERVER_ENV.map(([name, help]) => {
      const rule = spec?.server_env?.[name] || {};
      const control = rule.type === 'enum'
        ? html`<select class="input" value=${env[name] || ''} onChange=${(e) => onSet(name, e.target.value)}>
            <option value="">${t('param.auto')}</option>${rule.options.map((o) => html`<option value=${o}>${o}</option>`)}</select>`
        : html`<input class="input" value=${env[name] || ''} placeholder=${t('param.auto')} onChange=${(e) => onSet(name, e.target.value)} />`;
      return html`<label><span class="lbl">${name} <${HelpButton} id=${help} /></span>${control}</label>`;
    })}</div>`;
}

function ForeignEnvList({ detected }) {
  // значения чужого сервера можно перенести в оценку видеопамяти
  const useInEstimate = () => {
    const kv = detected.OLLAMA_KV_CACHE_TYPE?.value;
    if (KV_TYPES.includes(kv)) saveSetting('vram.kv_cache_type', kv);
    const parallel = Number(detected.OLLAMA_NUM_PARALLEL?.value);
    if (parallel >= 1) saveSetting('vram.parallel', parallel);
  };
  return html`<p class="muted">${t('models.server_env.foreign')}</p>
    <ul class="env-list">${SERVER_ENV.map(([name, help]) => html`<li><code>${name}</code> <${HelpButton} id=${help} />
      ${detected[name] ? html` — <b>${detected[name].value}</b> <span class="muted">(${t(`models.env.source.${detected[name].source}`)})</span>`
        : html` <span class="muted">— ${t('models.env.unset')}</span>`}</li>`)}</ul>
    ${detected.OLLAMA_KV_CACHE_TYPE || detected.OLLAMA_NUM_PARALLEL
      ? html`<div class="row"><button type="button" class="btn small" onClick=${useInEstimate}>${t('models.env.use_in_estimate')}</button></div>` : null}`;
}

export function ServerEnvCard({ status }) {
  const env = useStore((s) => s.settings['ollama.server_env']) || {};
  const spec = useStore((s) => s.paramsSpec);
  const [detected, setDetected] = useState({});
  useEffect(() => { get('/ollama/env').then((r) => setDetected(r.vars)).catch(() => {}); }, [status?.state]);
  const own = status && (status.started_by_app || (status.state !== 'connected' && status.can_start));
  const setVar = (name, value) => saveSetting('ollama.server_env', { ...env, [name]: value });
  return html`<section class="card"><h2>${t('models.server_env')}</h2>
    ${own ? html`<${OwnEnvForm} env=${env} spec=${spec} onSet=${setVar} />` : html`<${ForeignEnvList} detected=${detected} />`}
  </section>`;
}
