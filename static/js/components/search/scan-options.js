// Параметры полного скана / гибрида / RAG-ответа и редактор промптов; для режима «точные слова» — только маска файлов.
import { html, useState } from '../../lib.js';
import { t, has } from '../../i18n.js';
import { Segmented, Switch, HelpButton, ParamRow } from '../common.js';

const UNIT_OPTIONS = () => [{ value: 'chars', label: t('scan.unit.chars') }, { value: 'tokens', label: t('scan.unit.tokens') }];

// Набор «полей» формы по текущим параметрам `so`: каждое поле — строка ParamRow с подписью, справкой и пояснением.
function scanFields(so, defs, set) {
  const field = (key, help, control) => html`<${ParamRow} htmlFor=${`so-${key}`} label=${t(`scan.opt.${key}`)} pname=${key} help=${help}
      hint=${has(`scan.opt.${key}.hint`) ? t(`scan.opt.${key}.hint`) : null}>${control}<//>`;
  const num = (key, help, { extra = null, ...attrs } = {}) => field(key, help, html`
    <input id=${`so-${key}`} class="input" type="number" min=${attrs.min ?? defs[key]?.min} max=${attrs.max ?? defs[key]?.max} step=${attrs.step}
      value=${so[key]} onInput=${(e) => e.target.value !== '' && set(key, Number(e.target.value))} />${extra}`);
  const text = (key, help) => field(key, help, html`<input id=${`so-${key}`} class="input" value=${so[key]} onInput=${(e) => set(key, e.target.value)} />`);
  const toggle = (key, help) => field(key, help, html`<${Switch} checked=${so[key]} onChange=${(v) => set(key, v)} />`);
  const select = (key, help, labelPrefix, extra = null) => field(key, help, html`
    <select id=${`so-${key}`} class="input" value=${so[key]} onChange=${(e) => set(key, e.target.value)}>
      ${(defs[key]?.options || []).map((o) => html`<option value=${o}>${t(`${labelPrefix}.${o}`)}</option>`)}</select>${extra}`);
  return { field, num, text, toggle, select };
}

function RagAnswerFields({ f }) {
  return html`<div class="params-grid cols2">
    ${f.select('answer_lang', 'scan_answer_lang', 'scan.lang')}
    ${f.toggle('citations', 'scan_citations')}
    ${f.num('final_num_predict', 'scan_final_num_predict')}
    ${f.toggle('no_think', 'scan_no_think')}</div>`;
}

function MainScanFields({ so, f, set }) {
  const customLang = so.answer_lang === 'custom'
    ? html`<input class="input" aria-label=${t('scan.opt.answer_lang_custom')} placeholder=${t('scan.opt.answer_lang_custom')} value=${so.answer_lang_custom}
        onInput=${(e) => set('answer_lang_custom', e.target.value)} />` : null;
  const unit = html`<${Segmented} value=${so.window_unit} ariaLabel=${t('scan.opt.window_unit')} onChange=${(v) => set('window_unit', v)} options=${UNIT_OPTIONS()} />`;
  return html`<div class="params-grid cols2">
    ${f.num('window_size', 'scan_window_size', { extra: unit })}
    ${f.num('overlap', 'scan_overlap')}
    ${f.num('parallel', 'scan_parallel')}
    ${f.select('final_mode', 'scan_final_mode', 'scan.final_mode')}
    ${f.select('answer_lang', 'scan_answer_lang', 'scan.lang', customLang)}
    ${f.toggle('first', 'scan_first')}
    ${f.toggle('citations', 'scan_citations')}</div>`;
}

function MoreScanFields({ f }) {
  return html`<div class="params-grid cols2">
    ${f.text('glob', 'scan_glob')}
    ${f.toggle('recursive', 'scan_recursive')}
    ${f.num('final_num_predict', 'scan_final_num_predict')}
    ${f.toggle('unload_after', 'scan_unload_after')}
    ${f.toggle('no_think', 'scan_no_think')}
    ${f.num('citations_threshold', 'scan_citations_threshold', { step: 0.01, min: 0.5, max: 1 })}
    ${f.text('none_words', 'scan_none_words')}</div>`;
}

export function ScanOptions({ so, spec, onChange, mode }) {
  const defs = Object.fromEntries((spec?.defs || []).map((d) => [d.key, d]));
  const set = (k, v) => onChange({ ...so, [k]: v });
  const [open, setOpen] = useState(false);
  const f = scanFields(so, defs, set);
  const prompts = (promptMode) => html`<${PromptEditor} so=${so} spec=${spec} onChange=${onChange} mode=${promptMode} />`;

  if (mode === 'rag') {
    return html`<section class="card"><h2>${t('search.scan_opts')}</h2>
      <${RagAnswerFields} f=${f} />
      <details class="adv-details"><summary>${t('search.prompts')}</summary>${prompts('rag')}</details></section>`;
  }
  return html`<section class="card"><h2>${t('search.scan_opts')}</h2>
    <${MainScanFields} so=${so} f=${f} set=${set} />
    <details class="adv-details" open=${open} onToggle=${(e) => setOpen(e.target.open)}><summary>${t('search.more_opts')}</summary>
      <${MoreScanFields} f=${f} />
      ${prompts(mode)}
    </details></section>`;
}

function PromptEditor({ so, spec, onChange, mode }) {
  if (!spec) return null;
  const set = (k, v) => {
    const prompts = { ...(so.prompts || {}) };
    if (v === undefined || v === spec.prompt_defaults[k]) delete prompts[k]; else prompts[k] = v;
    onChange({ ...so, prompts });
  };
  const keys = spec.prompt_keys.filter((k) => (mode === 'rag') === (k.startsWith('rag_') || k === 'lang'));
  return html`<div class="prompts"><h4>${t('search.prompts')} <${HelpButton} id="scan_prompts" /></h4>
    <p class="muted small-text">${t('search.prompts_hint', { list: spec.placeholders.map((p) => `{${p}}`).join(' ') })}</p>
    ${keys.map((k) => {
      const custom = so.prompts && so.prompts[k] !== undefined;
      return html`<div class="prompt-row"><label for=${`pr-${k}`}>${t(`scan.prompt.${k}`)}${custom ? html` <span class="cap flag-ok">${t('search.prompt_custom')}</span>` : null}</label>
        <textarea id=${`pr-${k}`} class="input mono" rows=${k.endsWith('user') || k === 'user' ? 5 : 2} value=${custom ? so.prompts[k] : spec.prompt_defaults[k]}
          onInput=${(e) => set(k, e.target.value)}></textarea>
        <button type="button" class="btn small" disabled=${!custom} onClick=${() => set(k, undefined)}>${t('search.prompt_reset')}</button></div>`;
    })}</div>`;
}

// Режим «точные слова»: модель не нужна, настраивается только набор файлов.
export function FilesOptions({ so, onChange }) {
  const set = (k, v) => onChange({ ...so, [k]: v });
  const f = scanFields(so, {}, set);
  return html`<section class="card"><h2>${t('search.files_opts')}</h2><div class="params-grid cols2">
    ${f.text('glob', 'scan_glob')}
    ${f.toggle('recursive', 'scan_recursive')}</div></section>`;
}
