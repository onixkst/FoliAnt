// Сравнение моделей: параметры сторон B–D и выборка окон.
import { html } from '../../lib.js';
import { t } from '../../i18n.js';
import { Segmented, Switch, HelpButton, ParamRow } from '../common.js';
import { ModelSelect } from '../modelselect.js';

const OVERRIDES = [['num_ctx', 1, 1], ['temperature', 0, 0.1], ['num_predict', 1, 1]];
const SAMPLE_MODES = ['all', 'first', 'random'];
const EXTRA_SIDES = 'CD';

// Параметры стороны сравнения, отличающиеся от основных (пустое поле — как у стороны A).
function Overrides({ value, onChange, label }) {
  const set = (k, raw) => {
    const next = { ...value };
    if (raw === '') delete next[k]; else next[k] = Number(raw);
    onChange(next);
  };
  return html`<div class="overrides row" aria-label=${label}>${OVERRIDES.map(([k, min, step]) => html`<label class="inline" key=${k}><code class="pname">${k}</code>
    <input class="input small" type="number" min=${min} step=${step} placeholder=${t('cmp.same_as_a')} value=${value[k] ?? ''} onInput=${(e) => set(k, e.target.value)} /></label>`)}</div>`;
}

function ExtraSide({ side, models, value, onChange, onRemove }) {
  return html`<div class="extra-side"><h4>${t('cmp.side_n', { side })}</h4>
    <div class="row"><${ModelSelect} models=${models} kind="llm" value=${value.llm} onChange=${(v) => onChange({ llm: v })} />
      <button type="button" class="btn small" onClick=${onRemove}>${t('cmp.remove_side')}</button></div>
    <${Overrides} value=${value.params || {}} onChange=${(v) => onChange({ params: v })} label=${t('cmp.side_params', { side })} /></div>`;
}

export function CompareCard({ opts, onChange, models }) {
  const set = (k, v) => onChange({ ...opts, [k]: v });
  const setNumber = (k) => (e) => e.target.value !== '' && set(k, Number(e.target.value));
  const extra = opts.extra || [];
  const setExtra = (i, patch) => set('extra', extra.map((x, n) => (n === i ? { ...x, ...patch } : x)));
  const sampleOptions = SAMPLE_MODES.map((m) => ({ value: m, label: t(`cmp.sample.${m}`) }));
  return html`<section class="card"><h2>${t('cmp.opts')} <${HelpButton} id="compare_models" /></h2>
    <p class="muted small-text">${t('cmp.opts_hint')}</p>
    <h4>${t('cmp.side_params', { side: 'B' })}</h4>
    <${Overrides} value=${opts.params_b || {}} onChange=${(v) => set('params_b', v)} label=${t('cmp.side_params', { side: 'B' })} />
    ${extra.map((x, i) => html`<${ExtraSide} key=${i} side=${EXTRA_SIDES[i]} models=${models} value=${x}
      onChange=${(patch) => setExtra(i, patch)} onRemove=${() => set('extra', extra.filter((_, n) => n !== i))} />`)}
    ${extra.length < EXTRA_SIDES.length ? html`<div class="row"><button type="button" class="btn small" onClick=${() => set('extra', [...extra, { llm: '', params: {} }])}>${t('cmp.add_side')}</button></div>` : null}
    <div class="params-grid cols2">
      <${ParamRow} label=${t('cmp.sample_mode')} help="compare_sample">
        <${Segmented} value=${opts.sample_mode} ariaLabel=${t('cmp.sample_mode')} onChange=${(v) => set('sample_mode', v)} options=${sampleOptions} /><//>
      <${ParamRow} htmlFor="cmp-n" label=${t('cmp.n')}>
        <input id="cmp-n" class="input" type="number" min="1" disabled=${opts.sample_mode === 'all'} value=${opts.n} onInput=${setNumber('n')} /><//>
      <${ParamRow} htmlFor="cmp-seed" label=${t('cmp.seed')}>
        <input id="cmp-seed" class="input" type="number" min="0" disabled=${opts.sample_mode !== 'random'} value=${opts.seed} onInput=${setNumber('seed')} /><//>
      <${ParamRow} label=${t('cmp.unload_between')} help="compare_unload"><${Switch} checked=${opts.unload_between} onChange=${(v) => set('unload_between', v)} /><//>
      <${ParamRow} label=${t('cmp.final')}><${Switch} checked=${opts.final} onChange=${(v) => set('final', v)} /><//>
    </div></section>`;
}
