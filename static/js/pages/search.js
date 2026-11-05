// Раздел «Поиск»: вопрос, режим, область, модель и параметры, сводка перед запуском.
import { html, useEffect, useRef, useState } from '../lib.js';
import { useStore, state, setState, toast } from '../store.js';
import { t, tn, has } from '../i18n.js';
import { post } from '../api.js';
import { Icon } from '../icons.js';
import { formatDuration } from '../format.js';
import { PageHeader, Segmented, Switch, HelpButton, TrafficLight } from '../components/common.js';
import { ModelSelect } from '../components/modelselect.js';
import { ParamsPanel } from '../components/params.js';
import { WarningList } from '../components/warnings.js';
import { pickPaths, nativeAvailable, pickNative } from '../components/filepicker.js';
import { loadModels, saveSetting } from '../models-api.js';
import { loadDocs } from '../docling-api.js';
import { loadSearchOptions, saveScanOptions, saveTargets, saveRagOptions, saveCompareOptions } from '../search-api.js';
import { IndexCard, RagOptions } from '../components/search/rag.js';
import { TemplatesCard } from '../components/templates.js';

const SEP = /[\\/]/;
const baseName = (p) => p.split(SEP).pop();
const isUnder = (child, folder) => child.startsWith(folder.replace(/[\\/]+$/, '') + (child.includes('\\') ? '\\' : '/'));

// --- Область поиска ---------------------------------------------------------------------------------------------
function Scope({ targets }) {
  const docs = useStore((s) => s.docling?.docs) || [];
  const outDir = useStore((s) => s.settings['docling.output_dir']);
  const [q, setQ] = useState('');
  useEffect(() => { loadDocs().catch(() => {}); }, []);
  const docPaths = new Set(docs.map((d) => d.md_path));
  const folders = targets.filter((p) => !docPaths.has(p) && !/\.[A-Za-z0-9]{1,5}$/.test(baseName(p)));
  const viaFolder = (p) => folders.some((f) => isUnder(p, f));
  const extras = targets.filter((p) => !docPaths.has(p));
  const shown = docs.filter((d) => !q || d.md_path.toLowerCase().includes(q.toLowerCase()));
  const toggle = (p) => saveTargets(targets.includes(p) ? targets.filter((x) => x !== p) : [...targets, p]);
  const setMany = (list, on) => {
    const set = new Set(targets);
    for (const p of list) { if (on) set.add(p); else set.delete(p); }
    saveTargets([...set]);
  };
  const add = async (mode) => {
    const opts = mode === 'folder' ? { mode: 'folder', title: t('search.pick_folder') } : { mode: 'files', exts: ['md'], title: t('search.pick_files') };
    const r = nativeAvailable() ? await pickNative(opts) : await pickPaths(opts);
    if (r && r.length) saveTargets([...new Set([...targets, ...r])]);
  };
  return html`<section class="card"><h2>${t('search.scope')} <${HelpButton} id="search_scope" /></h2>
    <div class="toolbar">
      <input type="search" class="input" placeholder=${t('search.scope_filter')} aria-label=${t('search.scope_filter')} value=${q} onInput=${(e) => setQ(e.target.value)} />
      <button type="button" class="btn small" onClick=${() => setMany(shown.map((d) => d.md_path), true)}>${t('search.select_shown')}</button>
      <button type="button" class="btn small" onClick=${() => setMany(docs.map((d) => d.md_path), false)}>${t('search.select_none')}</button>
      ${outDir ? html`<button type="button" class="btn small" title=${outDir} onClick=${() => saveTargets([outDir])}>${t('search.whole_workfolder')}</button>` : null}
      <span class="spacer"></span>
      <button type="button" class="btn small" onClick=${() => add('folder')}><${Icon} name="folder" size=${14} /> ${t('search.add_folder')}</button>
      <button type="button" class="btn small" onClick=${() => add('files')}><${Icon} name="file" size=${14} /> ${t('search.add_files')}</button>
    </div>
    ${extras.length ? html`<ul class="chips" aria-label=${t('search.extra_targets')}>${extras.map((p) => html`<li class="chip-tag" title=${p}>
        <${Icon} name=${folders.includes(p) ? 'folder' : 'file'} size=${13} /> ${baseName(p) || p}
        <button type="button" class="icon-btn" aria-label=${t('common.remove')} onClick=${() => toggle(p)}><${Icon} name="x" size=${12} /></button></li>`)}</ul>` : null}
    ${docs.length === 0 ? html`<p class="muted pad">${t('search.no_docs')}</p>` : html`
      <div class="scope-list" role="group" aria-label=${t('search.scope')}>${shown.map((d) => {
        const name = baseName(d.md_path);
        const via = viaFolder(d.md_path);
        const lvl = d.quality?.level;
        return html`<label class="scope-row" key=${d.id}>
          <input type="checkbox" checked=${via || targets.includes(d.md_path)} disabled=${via} onChange=${() => toggle(d.md_path)} />
          <span class="scope-name">${name}</span>
          <span class="muted small-text">${d.pages ? tn('unit.pages', d.pages) : ''}</span>
          ${lvl && lvl !== 'green' ? html`<span class=${`dot ${lvl === 'red' ? 'err' : 'warn'}`} title=${t(`docling.quality.${lvl}`)}></span>` : null}
        </label>`;
      })}</div>`}
    <p class="muted small-text">${tn('search.selected', targets.length)}</p>
  </section>`;
}

// --- Параметры скана ----------------------------------------------------------------------------------------------
const NUM = [['window_size', 'scan_window_size'], ['overlap', 'scan_overlap'], ['parallel', 'scan_parallel'], ['final_num_predict', 'scan_final_num_predict']];

function ScanOptions({ so, spec, onChange, mode }) {
  const defs = Object.fromEntries((spec?.defs || []).map((d) => [d.key, d]));
  const set = (k, v) => onChange({ ...so, [k]: v });
  const [open, setOpen] = useState(false);
  const field = (key, help, control) => html`<div class="param-row"><label for=${`so-${key}`}>${t(`scan.opt.${key}`)} <code class="pname">${key}</code></label>
      <div class="param-control">${control}<${HelpButton} id=${help} /></div>
      ${has(`scan.opt.${key}.hint`) ? html`<div class="muted small-text">${t(`scan.opt.${key}.hint`)}</div>` : null}</div>`;
  const num = (key, help) => field(key, help, html`<input id=${`so-${key}`} class="input" type="number" min=${defs[key]?.min} max=${defs[key]?.max} value=${so[key]}
    onInput=${(e) => e.target.value !== '' && set(key, Number(e.target.value))} />`);
  return html`<section class="card"><h2>${t('search.scan_opts')}</h2>
    ${mode === 'rag' ? html`<div class="params-grid cols2">
        ${field('answer_lang', 'scan_answer_lang', html`<select id="so-answer_lang" class="input" value=${so.answer_lang} onChange=${(e) => set('answer_lang', e.target.value)}>
          ${(defs.answer_lang?.options || []).map((o) => html`<option value=${o}>${t(`scan.lang.${o}`)}</option>`)}</select>`)}
        ${field('citations', 'scan_citations', html`<${Switch} checked=${so.citations} onChange=${(v) => set('citations', v)} />`)}
        ${num('final_num_predict', 'scan_final_num_predict')}
        ${field('no_think', 'scan_no_think', html`<${Switch} checked=${so.no_think} onChange=${(v) => set('no_think', v)} />`)}</div>
      <details class="adv-details"><summary>${t('search.prompts')}</summary><${PromptEditor} so=${so} spec=${spec} onChange=${onChange} mode="rag" /></details>` : html`
    <div class="params-grid cols2">
      ${field('window_size', 'scan_window_size', html`<input id="so-window_size" class="input" type="number" min=${defs.window_size?.min} max=${defs.window_size?.max} value=${so.window_size}
          onInput=${(e) => e.target.value !== '' && set('window_size', Number(e.target.value))} />
        <${Segmented} value=${so.window_unit} ariaLabel=${t('scan.opt.window_unit')} onChange=${(v) => set('window_unit', v)}
          options=${[{ value: 'chars', label: t('scan.unit.chars') }, { value: 'tokens', label: t('scan.unit.tokens') }]} />`)}
      ${num('overlap', 'scan_overlap')}
      ${num('parallel', 'scan_parallel')}
      ${field('final_mode', 'scan_final_mode', html`<select id="so-final_mode" class="input" value=${so.final_mode} onChange=${(e) => set('final_mode', e.target.value)}>
        ${(defs.final_mode?.options || []).map((o) => html`<option value=${o}>${t(`scan.final_mode.${o}`)}</option>`)}</select>`)}
      ${field('answer_lang', 'scan_answer_lang', html`<select id="so-answer_lang" class="input" value=${so.answer_lang} onChange=${(e) => set('answer_lang', e.target.value)}>
          ${(defs.answer_lang?.options || []).map((o) => html`<option value=${o}>${t(`scan.lang.${o}`)}</option>`)}</select>
        ${so.answer_lang === 'custom' ? html`<input class="input" aria-label=${t('scan.opt.answer_lang_custom')} placeholder=${t('scan.opt.answer_lang_custom')} value=${so.answer_lang_custom}
          onInput=${(e) => set('answer_lang_custom', e.target.value)} />` : null}`)}
      ${field('first', 'scan_first', html`<${Switch} checked=${so.first} onChange=${(v) => set('first', v)} />`)}
      ${field('citations', 'scan_citations', html`<${Switch} checked=${so.citations} onChange=${(v) => set('citations', v)} />`)}
    </div>
    <details class="adv-details" open=${open} onToggle=${(e) => setOpen(e.target.open)}><summary>${t('search.more_opts')}</summary>
      <div class="params-grid cols2">
        ${field('glob', 'scan_glob', html`<input id="so-glob" class="input" value=${so.glob} onInput=${(e) => set('glob', e.target.value)} />`)}
        ${field('recursive', 'scan_recursive', html`<${Switch} checked=${so.recursive} onChange=${(v) => set('recursive', v)} />`)}
        ${num('final_num_predict', 'scan_final_num_predict')}
        ${field('unload_after', 'scan_unload_after', html`<${Switch} checked=${so.unload_after} onChange=${(v) => set('unload_after', v)} />`)}
        ${field('no_think', 'scan_no_think', html`<${Switch} checked=${so.no_think} onChange=${(v) => set('no_think', v)} />`)}
        ${field('citations_threshold', 'scan_citations_threshold', html`<input id="so-citations_threshold" class="input" type="number" step="0.01" min="0.5" max="1" value=${so.citations_threshold}
          onInput=${(e) => e.target.value !== '' && set('citations_threshold', Number(e.target.value))} />`)}
        ${field('none_words', 'scan_none_words', html`<input id="so-none_words" class="input" value=${so.none_words} onInput=${(e) => set('none_words', e.target.value)} />`)}
      </div>
      <${PromptEditor} so=${so} spec=${spec} onChange=${onChange} mode=${mode} />
    </details>`}
  </section>`;
}

function PromptEditor({ so, spec, onChange, mode }) {
  if (!spec) return null;
  const set = (k, v) => {
    const prompts = { ...(so.prompts || {}) };
    if (v === undefined || v === spec.prompt_defaults[k]) delete prompts[k]; else prompts[k] = v;
    onChange({ ...so, prompts });
  };
  return html`<div class="prompts"><h4>${t('search.prompts')} <${HelpButton} id="scan_prompts" /></h4>
    <p class="muted small-text">${t('search.prompts_hint', { list: spec.placeholders.map((p) => `{${p}}`).join(' ') })}</p>
    ${spec.prompt_keys.filter((k) => (mode === 'rag') === (k.startsWith('rag_') || k === 'lang')).map((k) => {
      const custom = so.prompts && so.prompts[k] !== undefined;
      return html`<div class="prompt-row"><label for=${`pr-${k}`}>${t(`scan.prompt.${k}`)}${custom ? html` <span class="cap flag-ok">${t('search.prompt_custom')}</span>` : null}</label>
        <textarea id=${`pr-${k}`} class="input mono" rows=${k.endsWith('user') || k === 'user' ? 5 : 2} value=${custom ? so.prompts[k] : spec.prompt_defaults[k]}
          onInput=${(e) => set(k, e.target.value)}></textarea>
        <button type="button" class="btn small" disabled=${!custom} onClick=${() => set(k, undefined)}>${t('search.prompt_reset')}</button></div>`;
    })}</div>`;
}

// --- Сводка и запуск ------------------------------------------------------------------------------------------------
function Summary({ plan, busy, error, mode, cmp }) {
  if (error) return html`<p class="err-text">${error}</p>`;
  if (!plan) return html`<p class="muted">${busy ? t('search.summary_loading') : t('search.summary_none')}</p>`;
  const est = plan.est_seconds;
  return html`<div class="summary" aria-live="polite">
    <div class="summary-grid">
      <div><span class="muted">${t('search.sum.files')}</span><b>${plan.files}</b></div>
      ${mode === 'scan' || mode === 'hybrid' ? html`<div><span class="muted">${t(mode === 'hybrid' ? 'search.sum.windows_possible' : 'search.sum.windows')}</span><b>${plan.approx ? '≈ ' : ''}${plan.windows}</b></div>` : null}
      ${plan.index ? html`<div><span class="muted">${t('search.sum.index')}</span><b>${plan.index.fresh} / ${plan.index.total}</b></div>` : null}
      <div><span class="muted">${t('search.sum.chars')}</span><b>${Math.round(plan.chars / 1000)} ${t('search.sum.k')}</b></div>
      ${mode === 'scan' ? html`<div><span class="muted">${t('search.sum.time')}</span><b>${est ? `≈ ${formatDuration(est)}` : t('search.sum.time_unknown')}</b></div>` : null}
    </div>
    ${mode === 'scan' && est ? html`<p class="muted small-text">${t('search.sum.time_hint', { s: plan.sec_per_window.toFixed(1) })}</p>` : mode === 'scan' ? html`<p class="muted small-text">${t('search.sum.time_none_hint')}</p>` : null}
    ${cmp && plan.compare ? html`<p class="cmp-sum"><b>${t('cmp.sum', { n: plan.compare.n, all: plan.compare.n_all })}</b>
        ${plan.compare.est_seconds ? ` · ${plan.compare.sides > 2 ? t('cmp.sum_time_n', { total: formatDuration(plan.compare.est_seconds) }) : t('cmp.sum_time', { a: formatDuration(plan.compare.est_a), b: formatDuration(plan.compare.est_b), total: formatDuration(plan.compare.est_seconds) })}` : ` · ${t('cmp.sum_time_unknown')}`}</p>` : null}
    ${plan.unreadable?.length ? html`<p class="err-text">${t('search.sum.unreadable', { names: plan.unreadable.slice(0, 3).join(', ') })}</p>` : null}
    <${WarningList} warnings=${plan.warnings} withFixes=${true} />
  </div>`;
}

let planSeq = 0;

export function SearchPage() {
  const settings = useStore((s) => s.settings);
  const models = useStore((s) => s.modelsData?.models);
  const ollama = useStore((s) => s.ollama);
  const spec = useStore((s) => s.searchOpts);
  const draft = useStore((s) => s.searchDraft) || { question: '' };
  useStore((s) => s.rev);
  const [plan, setPlan] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [starting, setStarting] = useState(false);
  const [preview, setPreview] = useState(null);
  const [autoRun, setAutoRun] = useState(false);
  const [previewBusy, setPreviewBusy] = useState(false);
  const targets = settings['search.targets'] || [];
  const so = settings['scan.options'];
  const rag = settings['rag.options'];
  const params = settings['model.params'];
  const mode = settings['search.mode'] || 'scan';
  const llm = settings['models.llm'];
  const llmFinal = settings['models.llm_final'];
  const embed = settings['models.embed'];
  const llmB = settings['models.llm_b'];
  const cmpOpts = settings['compare.options'];
  const cmpOn = Boolean(draft.compare) && (mode === 'scan' || mode === 'hybrid');

  useEffect(() => { loadModels(false).catch(() => {}); loadSearchOptions().catch(() => {}); }, []);

  const body = () => ({ question: draft.question, targets, mode, llm, llm_final: llmFinal, embed_model: embed, params, scan: so, rag,
    ...(cmpOn ? { llm_b: llmB, compare: cmpOpts } : {}) });
  const key = JSON.stringify([draft.question.trim() === '', targets, mode, llm, llmFinal, embed, params, so, rag, cmpOn, llmB, cmpOpts, ollama?.state, models && models.length]);
  const loadPlan = async (my) => {
    try {
      const p = await post('/search/plan', body());
      if (my === planSeq) { setPlan(p); setError(null); }
    } catch (e) { if (my === planSeq) { setError(e.detail?.message || e.message); setPlan(null); } }
    if (my === planSeq) setBusy(false);
  };
  useEffect(() => {                                     // сводка пересчитывается с задержкой
    if (!so || !params || !rag || !cmpOpts) return undefined;
    const my = ++planSeq;
    setBusy(true);
    setPreview(null);
    const timer = setTimeout(() => loadPlan(my), 600);
    return () => clearTimeout(timer);
  }, [key]);
  useEffect(() => {                                     // «Исправить» у предупреждения INDEX_STALE
    const h = () => buildIndex();
    window.addEventListener('foliant-build-index', h);
    return () => window.removeEventListener('foliant-build-index', h);
  });

  const start = async () => {
    setStarting(true);
    try {
      const r = await post(cmpOn ? '/search/compare' : '/search/scan', body());
      location.hash = `#/task/${r.task.id}`;
    } catch (e) {
      const d = e.detail || {};
      if (d.warnings) setPlan((p) => ({ ...(p || {}), warnings: d.warnings, blocked: true }));
      toast('error', 'toast.command_failed', { reason: d.message || e.message });
    }
    setStarting(false);
  };
  const buildIndex = async () => {
    try {
      const r = await post('/index/build', body());
      location.hash = `#/task/${r.task.id}`;
    } catch (e) { toast('error', 'toast.command_failed', { reason: e.detail?.message || e.message }); }
  };
  const clearIndex = async () => {
    if (!window.confirm(t('index.clear_confirm'))) return;
    try {
      await post('/index/clear', { targets, glob: so.glob });
      toast('success', 'index.cleared');
      planSeq += 1; await loadPlan(planSeq);
    } catch (e) { toast('error', 'toast.command_failed', { reason: e.detail?.message || e.message }); }
  };
  const runPreview = async () => {
    setPreviewBusy(true);
    try { setPreview(await post('/search/preview', body())); }
    catch (e) { toast('error', 'toast.command_failed', { reason: e.detail?.message || e.message }); }
    setPreviewBusy(false);
  };
  useEffect(() => { if (autoRun && !starting) { setAutoRun(false); if (draft.question.trim()) start(); } }, [autoRun]);   // «Запустить» из шаблона: настройки уже применены
  const setDraft = (patch) => setState({ searchDraft: { ...draft, ...patch } });
  const applyPreset = (name, preset) => {
    const s = preset.search || {};
    saveScanOptions({ ...so, window_size: s.window_size ?? so.window_size, overlap: s.overlap ?? so.overlap }, 0);
  };
  const setMode = (m) => saveSetting('search.mode', m);
  if (!so || !params || !rag || !cmpOpts) return html`<${PageHeader} title=${t('nav.search')} />`;
  const canStart = plan && !plan.blocked && !starting;
  useEffect(() => {                                     // горячая клавиша «Искать» (назначается в настройках)
    const h = () => { if (canStart && draft.question.trim()) start(); };
    window.addEventListener('foliant-search-run', h);
    return () => window.removeEventListener('foliant-search-run', h);
  });
  const reasons = plan && plan.blocked ? (plan.reasons || []).filter((r) => r !== 'warnings') : [];
  const needsLlm = mode === 'scan' || mode === 'hybrid' || (mode === 'rag' && !rag.no_llm);
  const quick = plan && plan.files ? t('search.quick_sum', { files: plan.files, windows: plan.windows }) : '';
  return html`<${PageHeader} title=${t('nav.search')} />
    <section class="card">
      <label for="q" class="label">${t('search.question')}</label>
      <textarea id="q" class="input question" rows="3" placeholder=${t(mode === 'words' ? 'search.question_ph_words' : 'search.question_ph')} value=${draft.question}
        onInput=${(e) => setDraft({ question: e.target.value })}></textarea>
      <div class="row">
        <span class="muted">${t('search.mode')}</span> <${HelpButton} id="search_mode" />
        <${Segmented} value=${mode} ariaLabel=${t('search.mode')} onChange=${setMode}
          options=${['scan', 'rag', 'hybrid', 'words'].map((m) => ({ value: m, label: t(`search.mode.${m}`), title: t(`search.mode.${m}.desc`) }))} />
        <span class="spacer"></span>
        <button type="button" class="btn primary" disabled=${!canStart} onClick=${start}><${Icon} name="search" size=${15} /> ${t(cmpOn ? 'cmp.run' : 'search.run')}</button>
      </div>
      <p class="muted small-text quick-sum" aria-live="polite">${quick}${plan && plan.est_seconds ? ` · ≈ ${formatDuration(plan.est_seconds)}` : ''}
        ${reasons.length ? reasons.map((r) => t(`search.blocked.${r}`)).join(' · ') : ''}
        ${plan && plan.blocked && !reasons.length ? t('search.blocked.warnings') : ''}</p>
    </section>
    ${draft.reopened ? html`<section class="card reopened" role="status"><${Icon} name="info" size=${16} /> <span>${t('history.reopened', { title: draft.reopened.title })}</span>
        ${draft.reopened.resumable ? html`<button type="button" class="btn small primary" onClick=${() => post(`/tasks/${draft.reopened.id}/continue`).then(() => { location.hash = `#/task/${draft.reopened.id}`; })}>${t('history.continue_run')}</button>` : null}
        <button type="button" class="icon-btn" aria-label=${t('common.close')} onClick=${() => setDraft({ reopened: null })}><${Icon} name="x" size=${14} /></button></section>` : null}
    <${TemplatesCard} question=${draft.question} mode=${mode} so=${so} rag=${rag} params=${params} targets=${targets}
      onApplied=${(question) => setDraft({ question })} onRun=${() => setAutoRun(true)} />
    <${Scope} targets=${targets} />
    ${mode !== 'scan' ? html`<${IndexCard} mode=${mode} rag=${rag} spec=${spec?.rag} onRag=${saveRagOptions} embed=${embed} models=${models}
      plan=${plan} onBuild=${buildIndex} onClear=${clearIndex} busy=${busy} />` : null}
    <${RagOptions} mode=${mode} rag=${rag} spec=${spec?.rag} onRag=${saveRagOptions} preview=${preview} previewBusy=${previewBusy} models=${models}
      onPreview=${runPreview} canPreview=${Boolean(draft.question.trim()) && plan?.index?.fresh > 0} />
    ${needsLlm ? html`<section class="card"><h2>${t('search.model')}</h2>
      <div class="row first"><label class="inline">${cmpOn ? t('cmp.model_a') : t('search.llm')}
          <${ModelSelect} models=${models} kind="llm" value=${llm} onChange=${(v) => saveSetting('models.llm', v)} /></label>
        ${cmpOn ? html`<label class="inline">${t('cmp.model_b')}
          <${ModelSelect} models=${models} kind="llm" value=${llmB} onChange=${(v) => saveSetting('models.llm_b', v)} /></label>` : null}
        ${mode !== 'rag' && !cmpOn ? html`<label class="inline">${t('search.llm_final')}
          <${ModelSelect} models=${models} kind="llm" value=${llmFinal} emptyLabel=${t('search.same_model')} onChange=${(v) => saveSetting('models.llm_final', v)} /></label>` : null}
        <a href="#/models">${t('nav.models')}</a></div>
      ${mode === 'scan' || mode === 'hybrid' ? html`<div class="row"><${Switch} checked=${cmpOn} onChange=${(v) => setDraft({ compare: v })} label=${t('cmp.toggle')} /><${HelpButton} id="compare_models" /></div>` : null}
      <details class="adv-details"><summary>${t('search.model_params')}</summary><${ParamsPanel} onPreset=${applyPreset} /></details>
    </section>` : null}
    ${cmpOn ? html`<${CompareCard} opts=${cmpOpts} onChange=${saveCompareOptions} models=${models} />` : null}
    ${needsLlm ? html`<${ScanOptions} so=${so} spec=${spec} onChange=${saveScanOptions} mode=${mode} />` : html`<${FilesOptions} so=${so} onChange=${saveScanOptions} />`}
    <section class="card"><h2>${t('search.summary')}</h2><${Summary} plan=${plan} busy=${busy} error=${error} mode=${mode} cmp=${cmpOn} /></section>`;
}

const OVERRIDES = [['num_ctx', 1, 1], ['temperature', 0, 0.1], ['num_predict', 1, 1]];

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

function CompareCard({ opts, onChange, models }) {
  const set = (k, v) => onChange({ ...opts, [k]: v });
  const extra = opts.extra || [];
  const setExtra = (i, patch) => set('extra', extra.map((x, n) => (n === i ? { ...x, ...patch } : x)));
  return html`<section class="card"><h2>${t('cmp.opts')} <${HelpButton} id="compare_models" /></h2>
    <p class="muted small-text">${t('cmp.opts_hint')}</p>
    <h4>${t('cmp.side_params', { side: 'B' })}</h4>
    <${Overrides} value=${opts.params_b || {}} onChange=${(v) => set('params_b', v)} label=${t('cmp.side_params', { side: 'B' })} />
    ${extra.map((x, i) => html`<div class="extra-side" key=${i}><h4>${t('cmp.side_n', { side: 'CD'[i] })}</h4>
      <div class="row"><${ModelSelect} models=${models} kind="llm" value=${x.llm} onChange=${(v) => setExtra(i, { llm: v })} />
        <button type="button" class="btn small" onClick=${() => set('extra', extra.filter((_, n) => n !== i))}>${t('cmp.remove_side')}</button></div>
      <${Overrides} value=${x.params || {}} onChange=${(v) => setExtra(i, { params: v })} label=${t('cmp.side_params', { side: 'CD'[i] })} /></div>`)}
    ${extra.length < 2 ? html`<div class="row"><button type="button" class="btn small" onClick=${() => set('extra', [...extra, { llm: '', params: {} }])}>${t('cmp.add_side')}</button></div>` : null}
    <div class="params-grid cols2">
      <div class="param-row"><label>${t('cmp.sample_mode')}</label><div class="param-control">
        <${Segmented} value=${opts.sample_mode} ariaLabel=${t('cmp.sample_mode')} onChange=${(v) => set('sample_mode', v)}
          options=${['all', 'first', 'random'].map((m) => ({ value: m, label: t(`cmp.sample.${m}`) }))} /><${HelpButton} id="compare_sample" /></div></div>
      <div class="param-row"><label for="cmp-n">${t('cmp.n')}</label><div class="param-control">
        <input id="cmp-n" class="input" type="number" min="1" disabled=${opts.sample_mode === 'all'} value=${opts.n} onInput=${(e) => e.target.value !== '' && set('n', Number(e.target.value))} /></div></div>
      <div class="param-row"><label for="cmp-seed">${t('cmp.seed')}</label><div class="param-control">
        <input id="cmp-seed" class="input" type="number" min="0" disabled=${opts.sample_mode !== 'random'} value=${opts.seed} onInput=${(e) => e.target.value !== '' && set('seed', Number(e.target.value))} /></div></div>
      <div class="param-row"><label>${t('cmp.unload_between')}</label><div class="param-control"><${Switch} checked=${opts.unload_between} onChange=${(v) => set('unload_between', v)} /><${HelpButton} id="compare_unload" /></div></div>
      <div class="param-row"><label>${t('cmp.final')}</label><div class="param-control"><${Switch} checked=${opts.final} onChange=${(v) => set('final', v)} /></div></div>
    </div></section>`;
}

function FilesOptions({ so, onChange }) {
  const set = (k, v) => onChange({ ...so, [k]: v });
  return html`<section class="card"><h2>${t('search.files_opts')}</h2><div class="params-grid cols2">
    <div class="param-row"><label for="so-glob">${t('scan.opt.glob')} <code class="pname">glob</code></label>
      <div class="param-control"><input id="so-glob" class="input" value=${so.glob} onInput=${(e) => set('glob', e.target.value)} /><${HelpButton} id="scan_glob" /></div></div>
    <div class="param-row"><label>${t('scan.opt.recursive')}</label>
      <div class="param-control"><${Switch} checked=${so.recursive} onChange=${(v) => set('recursive', v)} /><${HelpButton} id="scan_recursive" /></div></div>
  </div></section>`;
}
