// Настройки конвертации (п. 6.2 ТЗ): строятся по спецификации и интроспекции версии Docling.
import { html, useState } from '../../lib.js';
import { useStore } from '../../store.js';
import { t, has } from '../../i18n.js';
import { HelpButton, Switch } from '../common.js';
import { saveOptions } from '../../docling-api.js';

const GROUPS = ['ocr', 'accel', 'tables', 'enrich', 'images', 'output', 'job'];
const LANGS = ['ru', 'en', 'de', 'fr', 'es', 'it', 'uk', 'pl'];
const HELP = { do_ocr: 'do_ocr', ocr_engine: 'ocr_engine', ocr_langs: 'ocr_langs', force_full_page_ocr: 'force_full_page_ocr',
  device: 'accelerator', num_threads: 'accelerator', do_tables: 'tables', table_mode: 'tables', do_formulas: 'formulas_code',
  do_code: 'formulas_code', do_picture_classification: 'pictures', do_picture_description: 'pictures', images_scale: 'images_scale',
  generate_page_images: 'images_scale', output_formats: 'output_formats', document_timeout: 'doc_timeout', name_template: 'name_template',
  portion_pages: 'portion_pages', skip_existing: 'skip_existing', on_error: 'on_error', unload_ollama: 'unload_ollama', recursive: 'recursive' };

function Row({ def, avail, children }) {
  const off = avail && !avail.available;
  return html`<div class=${`opt-row${off ? ' unavailable' : ''}`}>
    <div class="opt-label"><span>${t(`docopt.${def.key}`)}</span>
      ${def.heavy ? html`<span class="badge heavy" title=${t('docopt.heavy_hint')}>${t('docopt.heavy')}</span>` : null}
      ${HELP[def.key] ? html`<${HelpButton} id=${HELP[def.key]} />` : null}</div>
    <div class="opt-control">${children}</div>
    ${off ? html`<div class="muted small-text">${t('docopt.unavailable')}</div>` : null}
  </div>`;
}

export function OptionsCard({ values, firstFile }) {
  const spec = useStore((s) => s.docling?.spec);
  const [extraLang, setExtraLang] = useState('');
  useStore((s) => s.rev);
  if (!spec || !values) return null;
  const av = spec.availability;
  const caps = spec.capabilities || {};
  const set = (k, v) => saveOptions({ ...values, [k]: v });
  const engines = caps.ocr_engines;
  const engineLangs = (caps.ocr_langs || {})[values.ocr_engine];
  const langList = [...new Set([...LANGS, ...values.ocr_langs])];
  const toggleLang = (l, on) => set('ocr_langs', on ? [...new Set([...values.ocr_langs, l])] : values.ocr_langs.filter((x) => x !== l));
  const field = (def) => {
    const v = values[def.key];
    const dis = av[def.key] && !av[def.key].available;
    if (def.type === 'bool') return html`<${Switch} checked=${Boolean(v)} disabled=${dis} onChange=${(x) => set(def.key, x)} />`;
    if (def.key === 'ocr_engine') {
      return html`<select class="input" value=${v} disabled=${dis} onChange=${(e) => set('ocr_engine', e.target.value)}>
        ${def.options.map((o) => html`<option value=${o} disabled=${engines && o !== 'auto' && !engines.includes(o)}>${t(`docopt.engine.${o}`)}${engines && o !== 'auto' && !engines.includes(o) ? ` — ${t('docopt.not_installed')}` : ''}</option>`)}</select>`;
    }
    if (def.key === 'ocr_langs') {
      return html`<div class="lang-grid">${langList.map((l) => html`<label class=${`chip${engineLangs && !engineLangs.includes(l) ? ' warn' : ''}`}
          title=${engineLangs && !engineLangs.includes(l) ? t('docopt.lang_missing') : ''}><input type="checkbox" checked=${values.ocr_langs.includes(l)}
          onChange=${(e) => toggleLang(l, e.target.checked)} /> ${l}</label>`)}
        <input class="input small" placeholder=${t('docopt.other_lang')} value=${extraLang} onInput=${(e) => setExtraLang(e.target.value)}
          onKeyDown=${(e) => { if (e.key === 'Enter' && extraLang.trim()) { toggleLang(extraLang.trim(), true); setExtraLang(''); } }} /></div>`;
    }
    if (def.key === 'output_formats') {
      return html`<div class="lang-grid">${spec.output_formats.map((f) => html`<label class="chip"><input type="checkbox" checked=${values.output_formats.includes(f)}
        disabled=${f === 'md'} onChange=${(e) => set('output_formats', e.target.checked ? [...values.output_formats, f] : values.output_formats.filter((x) => x !== f))} /> ${f}</label>`)}</div>`;
    }
    if (def.type === 'enum') {
      return html`<select class="input" value=${v} disabled=${dis} onChange=${(e) => set(def.key, e.target.value)}>
        ${def.options.map((o) => html`<option value=${o}>${has(`docopt.${def.key}.${o}`) ? t(`docopt.${def.key}.${o}`) : o}</option>`)}</select>`;
    }
    if (def.type === 'str') return html`<input class="input" value=${v} onChange=${(e) => set(def.key, e.target.value)} />`;
    return html`<input class="input narrow" type="number" min=${def.min ?? undefined} max=${def.max ?? undefined} step=${def.type === 'float' ? 0.25 : 1}
      placeholder=${def.nullable ? t('docopt.none') : ''} value=${v ?? ''} disabled=${dis}
      onInput=${(e) => set(def.key, e.target.value === '' ? (def.nullable ? null : def.default) : Number(e.target.value))} />`;
  };
  return html`<section class="card"><h2>${t('docling.options')}</h2>
    ${GROUPS.map((g) => {
      const defs = spec.defs.filter((d) => d.group === g);
      return html`<div class="opt-group" key=${g}><h3>${t(`docopt.group.${g}`)}</h3>
        ${defs.map((d) => html`<${Row} def=${d} avail=${av[d.key]} key=${d.key}>${field(d)}
          ${d.key === 'name_template' ? html`<div class="muted small-text">${t('docopt.name_template.example')}: <code>${exampleName(firstFile, values.name_template)}</code></div>` : null}<//>`)}</div>`;
    })}
    <div class="row"><button type="button" class="btn small" onClick=${() => saveOptions({ ...spec.defaults }, 0)}>${t('params.reset')}</button></div>
  </section>`;
}

// Пример имени результата (повторяет app/docling/naming.py для превью; настоящий расчёт — на сервере)
function exampleName(file, template) {
  if (!file) return '…';
  const rel = file.rel.replace(/\\/g, '/').split('/');
  const last = rel[rel.length - 1].replace(/\.[^.]+$/, '');
  const parts = [...rel.slice(0, -1), last];
  const v = { path: parts.join('__'), stem: last, ext: (file.ext || ''), parent: parts.length > 1 ? parts[parts.length - 2] : '', root: '' };
  return `${template.replace(/\{(\w+)\}/g, (m, k) => (k in v ? v[k] : m))}.md`;
}
