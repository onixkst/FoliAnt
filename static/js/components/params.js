// Параметры запуска модели (п. 5.3–5.4 ТЗ): пресеты, «Расширенные», у каждого параметра «?» с пояснением.
import { html, useEffect, useState } from '../lib.js';
import { useStore, state } from '../store.js';
import { t, has } from '../i18n.js';
import { Segmented, Switch, HelpButton } from './common.js';
import { loadSpec, saveParams, saveSetting } from '../models-api.js';

const PRESET_ORDER = ['fast', 'balanced', 'accurate'];

export function detectPreset(spec, params) {
  for (const name of PRESET_ORDER) {
    const p = spec.presets[name].params;
    if (spec.preset_keys.every((k) => params[k] === p[k])) return name;
  }
  return 'custom';
}

function ParamInput({ def, value, onChange }) {
  const id = `param-${def.key}`;
  const placeholder = def.nullable ? t('param.auto') : '';
  if (def.type === 'bool') {
    const v = value === true ? 'true' : value === false ? 'false' : '';
    return html`<select id=${id} class="input" value=${v} onChange=${(e) => onChange(e.target.value === '' ? null : e.target.value === 'true')}>
      ${def.nullable ? html`<option value="">${t('param.auto')}</option>` : null}
      <option value="true">${t('param.on')}</option><option value="false">${t('param.off')}</option></select>`;
  }
  if (def.type === 'strlist') {
    return html`<textarea id=${id} class="input" rows="2" placeholder=${t('param.stop.placeholder')} value=${(value || []).join('\n')}
      onInput=${(e) => onChange(e.target.value.split('\n').filter((x) => x !== ''))}></textarea>`;
  }
  if (def.type === 'str') {
    return html`<input id=${id} class="input" value=${value ?? ''} onInput=${(e) => onChange(e.target.value)} />`;
  }
  return html`<input id=${id} class="input" type="number" min=${def.min ?? undefined} max=${def.max ?? undefined}
      step=${def.step ?? (def.type === 'int' ? 1 : 'any')} placeholder=${placeholder} value=${value ?? ''}
      onInput=${(e) => { const v = e.target.value; onChange(v === '' ? null : Number(v)); }} />`;
}

export function ParamsPanel({ onChanged, onPreset }) {
  const params = useStore((s) => s.settings['model.params']);
  const advanced = useStore((s) => s.settings['ui.show_advanced']);
  const spec = useStore((s) => s.paramsSpec);
  const [err, setErr] = useState(null);
  useStore((s) => s.rev);
  useEffect(() => { loadSpec().catch((e) => setErr(e.message)); }, []);
  if (!spec || !params) return html`<p class="muted">${err || '…'}</p>`;
  const preset = detectPreset(spec, params);
  const set = (key, value) => {
    const next = { ...state.settings['model.params'], [key]: value };
    saveParams(next);
    onChanged && onChanged(next);
  };
  const applyPreset = (name) => {
    const next = { ...params, ...spec.presets[name].params };
    saveParams(next, 0);
    onChanged && onChanged(next);
    onPreset && onPreset(name, spec.presets[name]);
  };
  const defs = spec.defs.filter((d) => advanced || !d.advanced);
  return html`<div class="params">
    <div class="params-head">
      <div class="preset-row"><span class="muted">${t('params.preset')}</span> <${HelpButton} id="preset" />
        <${Segmented} value=${preset} ariaLabel=${t('params.preset')} onChange=${(v) => v !== 'custom' && applyPreset(v)}
          options=${[...PRESET_ORDER.map((p) => ({ value: p, label: t(`preset.${p}`), title: t(`preset.${p}.desc`) })),
            { value: 'custom', label: t('preset.custom') }]} /></div>
      <div class="preset-row"><${Switch} checked=${Boolean(advanced)} onChange=${(v) => saveSetting('ui.show_advanced', v)} label=${t('params.advanced')} />
        <${HelpButton} id="advanced" /></div>
    </div>
    <div class="params-grid">
      ${defs.map((d) => html`<div class=${`param-row${d.advanced ? ' adv' : ''}`} key=${d.key}>
        <label for=${`param-${d.key}`}>${t(`param.${d.key}`)} <code class="pname">${d.key}</code></label>
        <div class="param-control"><${ParamInput} def=${d} value=${params[d.key]} onChange=${(v) => set(d.key, v)} />
          <${HelpButton} id=${d.key} /></div>
        ${has(`param.${d.key}.hint`) ? html`<div class="muted small-text">${t(`param.${d.key}.hint`)}</div>` : null}
      </div>`)}
    </div>
    <div class="row"><button type="button" class="btn small" onClick=${() => { saveParams({ ...spec.defaults }, 0); onChanged && onChanged(spec.defaults); }}>${t('params.reset')}</button></div>
  </div>`;
}
