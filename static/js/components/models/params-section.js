// «Параметры запуска модели»: предупреждения, параметры генерации и оценка видеопамяти рядом.
import { html } from '../../lib.js';
import { t } from '../../i18n.js';
import { HelpButton } from '../common.js';
import { ParamsPanel } from '../params.js';
import { VramCard } from '../vram.js';
import { WarningList } from '../warnings.js';
import { saveSetting } from '../../models-api.js';

const KV_TYPES = ['f16', 'q8_0', 'q4_0'];

function VramOptions({ kv, parallel }) {
  return html`<div class="form-grid two vram-opts">
    <label><span class="lbl">${t('vram.kv_type')} <${HelpButton} id="kv_cache_type" /></span>
      <select class="input" value=${kv} onChange=${(e) => saveSetting('vram.kv_cache_type', e.target.value)}>
        ${KV_TYPES.map((k) => html`<option value=${k}>${k}</option>`)}</select></label>
    <label><span class="lbl">${t('vram.parallel')} <${HelpButton} id="num_parallel" /></span>
      <input class="input" type="number" min="1" max="64" value=${parallel} onChange=${(e) => saveSetting('vram.parallel', Number(e.target.value))} /></label>
  </div>`;
}

export function ModelParamsCard({ warnings, vram, settings }) {
  const params = settings['model.params'];
  return html`<section class="card"><h2>${t('models.params')}</h2>
    <${WarningList} warnings=${warnings} withFixes=${true} />
    <div class="params-layout">
      <${ParamsPanel} />
      <div class="vram-panel"><h3>${t('vram.title')}</h3>
        <${VramOptions} kv=${settings['vram.kv_cache_type']} parallel=${settings['vram.parallel']} />
        <${VramCard} data=${vram} model=${settings['models.llm']} numCtx=${params?.num_ctx} />
      </div></div>
  </section>`;
}
