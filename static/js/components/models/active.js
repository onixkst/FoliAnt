// Выбор активных моделей: LLM для поиска, LLM для итога и модель эмбеддингов.
import { html } from '../../lib.js';
import { useStore } from '../../store.js';
import { t } from '../../i18n.js';
import { HelpButton } from '../common.js';
import { ModelSelect } from '../modelselect.js';
import { saveSetting } from '../../models-api.js';

export function ActiveModels({ models }) {
  const settings = useStore((s) => s.settings);
  const select = (key, kind, id, extra = {}) => html`<${ModelSelect} models=${models} kind=${kind} value=${settings[key]} onChange=${(v) => saveSetting(key, v)} id=${id} ...${extra} />`;
  return html`<section class="card"><h2>${t('models.active')}</h2>
    <div class="form-grid two">
      <label><span class="lbl">${t('models.active.llm')} <${HelpButton} id="kind" /></span>${select('models.llm', 'llm', 'sel-llm')}</label>
      <label>${t('models.active.llm_final')}${select('models.llm_final', 'llm', 'sel-final', { emptyLabel: t('models.same_as_llm') })}</label>
      <label>${t('models.active.embed')}${select('models.embed', 'embedding', 'sel-embed')}</label>
    </div>
    <p class="muted">${t('models.embed_hint')}</p>
  </section>`;
}
