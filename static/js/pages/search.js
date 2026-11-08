// Раздел «Анализ документов»: вопрос, режим, область, модель и параметры, сводка перед запуском.
import { html, useEffect } from '../lib.js';
import { useStore, setState } from '../store.js';
import { t } from '../i18n.js';
import { post } from '../api.js';
import { Icon } from '../icons.js';
import { formatDuration } from '../format.js';
import { PageHeader, Segmented, Switch, HelpButton } from '../components/common.js';
import { ModelSelect } from '../components/modelselect.js';
import { ParamsPanel } from '../components/params.js';
import { loadModels, saveSetting } from '../models-api.js';
import { loadSearchOptions, saveScanOptions, saveRagOptions, saveCompareOptions } from '../search-api.js';
import { useSearchRun } from '../search-run.js';
import { IndexCard, RagOptions } from '../components/search/rag.js';
import { Scope } from '../components/search/scope.js';
import { ScanOptions, FilesOptions } from '../components/search/scan-options.js';
import { CompareCard } from '../components/search/compare-options.js';
import { Summary } from '../components/search/summary.js';
import { TemplatesCard } from '../components/templates.js';

const MODES = ['scan', 'rag', 'hybrid', 'words'];

// Причина, по которой запуск заблокирован, и краткая сводка под кнопкой «Искать».
function quickSummary(plan) {
  if (!plan) return '';
  const reasons = plan.blocked ? (plan.reasons || []).filter((r) => r !== 'warnings') : [];
  const parts = [];
  if (plan.files) parts.push(t('search.quick_sum', { files: plan.files, windows: plan.windows }));
  if (plan.est_seconds) parts.push(`≈ ${formatDuration(plan.est_seconds)}`);
  if (reasons.length) parts.push(reasons.map((r) => t(`search.blocked.${r}`)).join(' · '));
  else if (plan.blocked) parts.push(t('search.blocked.warnings'));
  return parts.join(' · ');
}

function QuestionCard({ draft, mode, cmpOn, run, onDraft }) {
  const setMode = (m) => saveSetting('search.mode', m);
  const modeOptions = MODES.map((m) => ({ value: m, label: t(`search.mode.${m}`), title: t(`search.mode.${m}.desc`) }));
  return html`<section class="card">
    <label for="q" class="label">${t('search.question')}</label>
    <textarea id="q" class="input question" rows="3" placeholder=${t(mode === 'words' ? 'search.question_ph_words' : 'search.question_ph')} value=${draft.question}
      onInput=${(e) => onDraft({ question: e.target.value })}></textarea>
    <div class="row">
      <span class="muted">${t('search.mode')}</span> <${HelpButton} id="search_mode" />
      <${Segmented} value=${mode} ariaLabel=${t('search.mode')} onChange=${setMode} options=${modeOptions} />
      <span class="spacer"></span>
      <button type="button" class="btn primary" disabled=${!run.canStart} onClick=${run.start}><${Icon} name="search" size=${15} /> ${t(cmpOn ? 'cmp.run' : 'search.run')}</button>
    </div>
    <p class="muted small-text quick-sum" aria-live="polite">${quickSummary(run.plan)}</p>
  </section>`;
}

// Баннер «открыто из истории»: показывается, когда раздел открыт кнопкой «Повторить» / «Продолжить».
function ReopenedBanner({ info, onClose }) {
  const resume = () => post(`/tasks/${info.id}/continue`).then(() => { location.hash = `#/task/${info.id}`; });
  return html`<section class="card reopened" role="status"><${Icon} name="info" size=${16} /> <span>${t('history.reopened', { title: info.title })}</span>
    ${info.resumable ? html`<button type="button" class="btn small primary" onClick=${resume}>${t('history.continue_run')}</button>` : null}
    <button type="button" class="icon-btn" aria-label=${t('common.close')} onClick=${onClose}><${Icon} name="x" size=${14} /></button></section>`;
}

function ModelCard({ cfg, models, mode, cmpOn, onCompare, onPreset }) {
  const compareAvailable = mode === 'scan' || mode === 'hybrid';
  const select = (kind, value, key, extra = {}) => html`<${ModelSelect} models=${models} kind=${kind} value=${value} onChange=${(v) => saveSetting(key, v)} ...${extra} />`;
  return html`<section class="card"><h2>${t('search.model')}</h2>
    <div class="row first">
      <label class="inline">${cmpOn ? t('cmp.model_a') : t('search.llm')}${select('llm', cfg.llm, 'models.llm')}</label>
      ${cmpOn ? html`<label class="inline">${t('cmp.model_b')}${select('llm', cfg.llmB, 'models.llm_b')}</label>` : null}
      ${mode !== 'rag' && !cmpOn ? html`<label class="inline">${t('search.llm_final')}${select('llm', cfg.llmFinal, 'models.llm_final', { emptyLabel: t('search.same_model') })}</label>` : null}
      <a href="#/models">${t('nav.models')}</a></div>
    ${compareAvailable ? html`<div class="row"><${Switch} checked=${cmpOn} onChange=${onCompare} label=${t('cmp.toggle')} /><${HelpButton} id="compare_models" /></div>` : null}
    <details class="adv-details"><summary>${t('search.model_params')}</summary><${ParamsPanel} onPreset=${onPreset} /></details>
  </section>`;
}

export function SearchPage() {
  const models = useStore((s) => s.modelsData?.models);
  const spec = useStore((s) => s.searchOpts);
  const draft = useStore((s) => s.searchDraft) || { question: '' };
  useStore((s) => s.rev);
  const mode = useStore((s) => s.settings['search.mode']) || 'scan';
  const cmpOn = Boolean(draft.compare) && (mode === 'scan' || mode === 'hybrid');
  const run = useSearchRun(draft, cmpOn);
  const { cfg } = run;
  useEffect(() => { loadModels(false).catch(() => {}); loadSearchOptions().catch(() => {}); }, []);

  if (!cfg.ready) return html`<${PageHeader} title=${t('nav.search')} />`;

  const setDraft = (patch) => setState({ searchDraft: { ...draft, ...patch } });
  const applyPreset = (name, preset) => {
    const s = preset.search || {};
    saveScanOptions({ ...cfg.so, window_size: s.window_size ?? cfg.so.window_size, overlap: s.overlap ?? cfg.so.overlap }, 0);
  };
  const needsLlm = mode === 'scan' || mode === 'hybrid' || (mode === 'rag' && !cfg.rag.no_llm);
  const hasIndex = run.plan?.index?.fresh > 0;

  return html`<${PageHeader} title=${t('nav.search')} />
    <${QuestionCard} draft=${draft} mode=${mode} cmpOn=${cmpOn} run=${run} onDraft=${setDraft} />
    ${draft.reopened ? html`<${ReopenedBanner} info=${draft.reopened} onClose=${() => setDraft({ reopened: null })} />` : null}
    <${TemplatesCard} question=${draft.question} mode=${mode} so=${cfg.so} rag=${cfg.rag} params=${cfg.params} targets=${cfg.targets}
      onApplied=${(question) => setDraft({ question })} onRun=${run.requestRun} />
    <${Scope} targets=${cfg.targets} />
    ${mode !== 'scan' ? html`<${IndexCard} mode=${mode} rag=${cfg.rag} spec=${spec?.rag} onRag=${saveRagOptions} embed=${cfg.embed} models=${models}
      plan=${run.plan} onBuild=${run.buildIndex} onClear=${run.clearIndex} busy=${run.busy} />` : null}
    <${RagOptions} mode=${mode} rag=${cfg.rag} spec=${spec?.rag} onRag=${saveRagOptions} preview=${run.preview} previewBusy=${run.previewBusy}
      models=${models} onPreview=${run.runPreview} canPreview=${Boolean(draft.question.trim()) && hasIndex} />
    ${needsLlm ? html`<${ModelCard} cfg=${cfg} models=${models} mode=${mode} cmpOn=${cmpOn} onCompare=${(v) => setDraft({ compare: v })} onPreset=${applyPreset} />` : null}
    ${cmpOn ? html`<${CompareCard} opts=${cfg.cmpOpts} onChange=${saveCompareOptions} models=${models} />` : null}
    ${needsLlm ? html`<${ScanOptions} so=${cfg.so} spec=${spec} onChange=${saveScanOptions} mode=${mode} />` : html`<${FilesOptions} so=${cfg.so} onChange=${saveScanOptions} />`}
    <section class="card"><h2>${t('search.summary')}</h2><${Summary} plan=${run.plan} busy=${run.busy} error=${run.error} mode=${mode} cmp=${cmpOn} /></section>`;
}
