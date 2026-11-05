// Индекс и параметры режимов RAG / «Гибрид» / «Точные слова».
import { html, useState } from '../../lib.js';
import { t, tn, has } from '../../i18n.js';
import { HelpButton, Switch, Segmented } from '../common.js';
import { ModelSelect } from '../modelselect.js';
import { saveSetting } from '../../models-api.js';

const num = (v) => (v === '' ? null : Number(v));

function Field({ id, label, help, hint, children }) {
  return html`<div class="param-row"><label for=${id}>${label}</label>
    <div class="param-control">${children}${help ? html`<${HelpButton} id=${help} />` : null}</div>
    ${hint ? html`<div class="muted small-text">${hint}</div>` : null}</div>`;
}

function useRagField(rag, onRag, spec) {
  const defs = Object.fromEntries((spec?.defs || []).map((d) => [d.key, d]));
  const set = (k, v) => onRag({ ...rag, [k]: v });
  const numField = (key, help) => html`<${Field} id=${`ro-${key}`} label=${t(`rag.opt.${key}`)} help=${help || `rag_${key}`}
      hint=${has(`rag.opt.${key}.hint`) ? t(`rag.opt.${key}.hint`) : null}>
    <input id=${`ro-${key}`} class="input" type="number" min=${defs[key]?.min} max=${defs[key]?.max} step=${defs[key]?.type === 'float' ? 0.05 : 1} value=${rag[key]}
      onInput=${(e) => e.target.value !== '' && set(key, num(e.target.value))} /><//>`;
  const sw = (key, help) => html`<${Field} id=${`ro-${key}`} label=${t(`rag.opt.${key}`)} help=${help || `rag_${key}`}><${Switch} checked=${rag[key]} onChange=${(v) => set(key, v)} /><//>`;
  return { set, numField, sw, defs };
}

// Состояние индекса области поиска и его настройки
export function IndexCard({ mode, rag, spec, onRag, embed, models, plan, onBuild, onClear, busy }) {
  const { set, numField } = useRagField(rag, onRag, spec);
  const idx = plan?.index;
  const withEmb = mode !== 'words';
  const stale = idx && idx.fresh < idx.total;
  return html`<section class="card"><h2>${t('index.title')} <${HelpButton} id="index_build" /></h2>
    ${idx ? html`<div class=${`index-line${stale ? ' stale' : ''}`} role="status">
        <b>${t('index.state', { fresh: idx.fresh, total: idx.total })}</b>
        ${idx.chunks ? html` <span class="muted">${tn('index.chunks', idx.chunks)}</span>` : null}
        ${stale ? html` <span class="muted">${t('index.todo', { missing: idx.missing, stale: idx.stale })}</span>` : null}
      </div>` : html`<p class="muted">${t('index.unknown')}</p>`}
    ${withEmb ? html`<div class="row first"><label class="inline">${t('index.embed_model')}
        <${ModelSelect} models=${models} kind="embedding" value=${embed} onChange=${(v) => saveSetting('models.embed', v)} /></label>
        <a href="#/models">${t('nav.models')}</a></div>
      <p class="muted small-text">${t('index.multilingual_hint')}</p>` : html`<p class="muted small-text">${t('index.words_hint')}</p>`}
    <div class="row">
      <button type="button" class="btn primary" disabled=${busy || !idx || (withEmb && !embed)} onClick=${onBuild}>${stale || !idx ? t('index.build') : t('index.update')}</button>
      <button type="button" class="btn" disabled=${busy} onClick=${onClear}>${t('index.clear')}</button>
      <span class="muted small-text">${withEmb ? t('index.build_hint_emb') : t('index.build_hint_words')}</span>
    </div>
    <details class="adv-details"><summary>${t('index.chunk_opts')}</summary>
      <div class="params-grid cols2">
        <${Field} id="ro-chunk_size" label=${t('rag.opt.chunk_size')} help="rag_chunk_size">
          <input id="ro-chunk_size" class="input" type="number" min="100" value=${rag.chunk_size} onInput=${(e) => e.target.value !== '' && set('chunk_size', num(e.target.value))} />
          <${Segmented} value=${rag.chunk_unit} ariaLabel=${t('rag.opt.chunk_unit')} onChange=${(v) => set('chunk_unit', v)}
            options=${[{ value: 'chars', label: t('scan.unit.chars') }, { value: 'tokens', label: t('scan.unit.tokens') }]} /><//>
        ${numField('chunk_overlap')}
        ${withEmb ? numField('batch') : null}
        ${withEmb ? html`<${Field} id="ro-query_prefix" label=${t('rag.opt.query_prefix')} help="rag_prefixes" hint=${t('rag.opt.prefix.hint')}>
          <input id="ro-query_prefix" class="input mono" placeholder=${t('rag.opt.prefix.auto')} value=${rag.query_prefix} onInput=${(e) => set('query_prefix', e.target.value)} /><//>
        <${Field} id="ro-doc_prefix" label=${t('rag.opt.doc_prefix')} help="rag_prefixes">
          <input id="ro-doc_prefix" class="input mono" placeholder=${t('rag.opt.prefix.auto')} value=${rag.doc_prefix} onInput=${(e) => set('doc_prefix', e.target.value)} /><//>` : null}
      </div></details>
  </section>`;
}

// Параметры поиска по режиму
export function RagOptions({ mode, rag, spec, onRag, preview, previewBusy, onPreview, canPreview, models }) {
  const { numField, sw, set } = useRagField(rag, onRag, spec);
  if (mode === 'scan') return null;
  return html`<section class="card"><h2>${t(`rag.opts.${mode}`)}</h2>
    <div class="params-grid cols2">
      ${mode === 'rag' ? html`${numField('top_k')}${numField('threshold')}${numField('neighbors')}${sw('no_llm')}` : null}
      ${mode === 'hybrid' ? html`${numField('hybrid_top_k')}${numField('max_windows')}` : null}
      ${mode !== 'words' ? html`${sw('use_fts')}${numField('fts_weight')}` : null}
      ${mode === 'words' ? html`${numField('words_limit')}
        <${Field} id="ro-words_match" label=${t('rag.opt.words_match')} help="rag_words_match"><${Segmented} value=${rag.words_match} ariaLabel=${t('rag.opt.words_match')}
          onChange=${(v) => set('words_match', v)} options=${[{ value: 'all', label: t('rag.words_match.all') }, { value: 'any', label: t('rag.words_match.any') }]} /><//>` : null}
      ${mode === 'rag' || mode === 'hybrid' ? html`${sw('hyde')}${sw('rerank')}` : null}
      ${(mode === 'rag' || mode === 'hybrid') && rag.rerank ? html`${numField('rerank_pool')}
        <${Field} id="ro-rerank_model" label=${t('rag.opt.rerank_model')} help="rag_rerank_model">
          <${ModelSelect} models=${models} kind="llm" value=${rag.rerank_model} emptyLabel=${t('search.same_model')} onChange=${(v) => set('rerank_model', v)} /><//>` : null}
      ${sw('unload_after')}
    </div>
    ${(mode === 'rag' || mode === 'hybrid') && (rag.hyde || rag.rerank) ? html`<p class="muted small-text">${t('rag.boost_cost')}</p>` : null}
    ${mode === 'hybrid' ? html`<div class="hybrid-preview">
        <div class="row first"><button type="button" class="btn" disabled=${!canPreview || previewBusy} onClick=${onPreview}>${t('rag.preview')}</button>
          <${HelpButton} id="hybrid_risk" /></div>
        ${preview ? html`<p class="preview-result"><b>${t('rag.preview_result', { selected: preview.selected, possible: preview.possible, pct: preview.savings_pct })}</b>
            ${preview.capped ? html` <span class="muted">${t('rag.preview_capped', { n: preview.capped })}</span>` : null}</p>` : null}
        <p class="muted small-text">${t('rag.hybrid_risk')}</p></div>` : null}
  </section>`;
}
