import { html, useEffect, useState, useRef } from '../lib.js';
import { useStore, state } from '../store.js';
import { t, tn } from '../i18n.js';
import { get, post, put } from '../api.js';
import { Icon } from '../icons.js';
import { formatBytes } from '../format.js';
import { PageHeader, TrafficLight, HelpButton, Switch } from '../components/common.js';
import { ParamsPanel } from '../components/params.js';
import { VramCard } from '../components/vram.js';
import { ModelSelect } from '../components/modelselect.js';
import { WarningList } from '../components/warnings.js';
import { loadModels, loadGpu, loadSpec, saveSetting, startOllama, unloadModels } from '../models-api.js';
import { toast } from '../store.js';
import { MemoryCard } from '../components/memory.js';

const SERVER_ENV = [
  ['OLLAMA_FLASH_ATTENTION', 'flash_attention'], ['OLLAMA_KV_CACHE_TYPE', 'kv_cache_type'], ['OLLAMA_NUM_PARALLEL', 'num_parallel'],
  ['OLLAMA_MAX_LOADED_MODELS', 'max_loaded_models'], ['OLLAMA_MODELS', 'models_dir'],
];

function ConnectionCard({ status, busy }) {
  const o = status || { state: 'unknown' };
  const cls = o.state === 'connected' ? 'ok' : 'err';
  return html`<section class="card"><h2>${t('models.connection')}</h2>
    <div class="conn-row">
      <span class=${`dot ${o.state === 'unknown' ? '' : cls}`} aria-hidden="true"></span>
      <b>${t(`models.state.${o.state}`, { version: o.version })}</b>
      <span class="muted mono">${o.url || ''}</span>
      <span class="spacer"></span>
      ${o.state !== 'connected' && o.can_start ? html`<button type="button" class="btn primary" disabled=${busy} onClick=${startOllama}><${Icon} name="play" size=${14} /> ${t('models.start')}</button>` : null}
      ${o.started_by_app ? html`<button type="button" class="btn" onClick=${async () => { await post('/ollama/stop'); loadModels().catch(() => {}); }}>${t('models.stop')}</button>` : null}
      <button type="button" class="btn" onClick=${() => loadModels().catch(() => {})}><${Icon} name="retry" size=${14} /> ${t('models.refresh')}</button>
    </div>
    ${o.state === 'not_found' ? html`<p class="muted">${t('models.not_found_hint')} <a href="#/settings">${t('nav.settings')}</a></p>` : null}
    ${o.state === 'down' ? html`<p class="muted">${t('models.down_hint')}</p>` : null}
    ${o.started_by_app ? html`<p class="muted">${t('models.started_by_app')}</p>` : null}
  </section>`;
}

function GpuCard({ gpu }) {
  const manual = useStore((s) => s.settings['gpu.manual_vram_gb']);
  const index = useStore((s) => s.settings['gpu.index']);
  const [draft, setDraft] = useState(null);
  if (!gpu) return null;
  const g = gpu.gpus && gpu.gpus[Math.min(index, gpu.gpus.length - 1)];
  const free = g ? g.free_mb / 1024 : null;
  const level = !g ? 'yellow' : free > 2 ? 'green' : free > 0.7 ? 'yellow' : 'red';
  return html`<section class="card"><h2>${t('models.gpu')} <${HelpButton} id="manual_vram" /></h2>
    ${g ? html`<div class="gpu-row">
        <${TrafficLight} level=${level} label=${g.name} />
        <span>${t('models.gpu.total')}: <b>${(g.total_mb / 1024).toFixed(1)} ${t('size.gb')}</b></span>
        <span>${t('models.gpu.free')}: <b>${(g.free_mb / 1024).toFixed(1)} ${t('size.gb')}</b></span>
        ${gpu.held_by_ollama_gb ? html`<span>${t('models.gpu.held')}: <b>${gpu.held_by_ollama_gb} ${t('size.gb')}</b></span>` : null}
      </div>
      ${gpu.gpus.length > 1 ? html`<label class="inline">${t('models.gpu.pick')}
        <select class="input" value=${index} onChange=${(e) => saveSetting('gpu.index', Number(e.target.value))}>
          ${gpu.gpus.map((x) => html`<option value=${x.index}>${x.index}: ${x.name}</option>`)}</select></label>` : null}`
      : html`<p><${Icon} name="info" size=${16} /> ${t(`models.gpu.state.${gpu.state}`)}</p><p class="muted">${gpu.message}</p>`}
    <div class="row"><label class="inline">${t('models.gpu.manual')}
      <input class="input narrow" type="number" min="0" max="512" step="0.5" placeholder=${t('param.auto')} value=${draft ?? (manual || '')}
        disabled=${Boolean(g)} onInput=${(e) => setDraft(e.target.value)}
        onBlur=${() => { if (draft !== null) { saveSetting('gpu.manual_vram_gb', Number(draft || 0)); setDraft(null); loadGpu(true); } }} /> ${t('size.gb')}</label>
      <button type="button" class="btn small" onClick=${() => loadGpu(true)}>${t('models.refresh')}</button></div>
  </section>`;
}

function ActiveModels({ models }) {
  const s = useStore((st) => st.settings);
  return html`<section class="card"><h2>${t('models.active')}</h2>
    <div class="form-grid two">
      <label><span class="lbl">${t('models.active.llm')} <${HelpButton} id="kind" /></span>
        <${ModelSelect} models=${models} kind="llm" value=${s['models.llm']} onChange=${(v) => saveSetting('models.llm', v)} id="sel-llm" /></label>
      <label>${t('models.active.llm_final')}
        <${ModelSelect} models=${models} kind="llm" value=${s['models.llm_final']} onChange=${(v) => saveSetting('models.llm_final', v)}
          emptyLabel=${t('models.same_as_llm')} id="sel-final" /></label>
      <label>${t('models.active.embed')}
        <${ModelSelect} models=${models} kind="embedding" value=${s['models.embed']} onChange=${(v) => saveSetting('models.embed', v)} id="sel-embed" /></label>
    </div>
    <p class="muted">${t('models.embed_hint')}</p>
  </section>`;
}

function ModelsTable({ models, kind, active, onPick }) {
  const rows = models.filter((m) => m.kind === kind);
  const setKind = async (m, value) => {
    await put('/models/kind', { model: m.name, kind: value });
    loadModels(false).catch(() => {});
  };
  return html`<section class="card"><h2>${t(`models.group.${kind}`)} <span class="muted">(${rows.length})</span></h2>
    ${rows.length === 0 ? html`<p class="muted">${t('models.empty')}</p>` : html`
    <div class="table-wrap"><table class="table models-table">
      <thead><tr><th>${t('models.col.name')}</th><th>${t('models.col.family')}</th><th>${t('models.col.size')}</th>
        <th>${t('models.col.ctx')}</th><th>${t('models.col.caps')}</th><th>${t('models.col.state')}</th><th></th></tr></thead>
      <tbody>${rows.map((m) => html`<tr key=${m.name} class=${m.name === active ? 'row-active' : ''}>
        <td><b>${m.name}</b>${m.show_error ? html` <span class="err-text" title=${m.show_error}><${Icon} name="alert" size=${14} /></span>` : null}</td>
        <td>${[m.family, m.parameter_size, m.quantization].filter(Boolean).join(' · ') || '—'}</td>
        <td>${formatBytes(m.size)}</td>
        <td>${m.context_length ? tn('models.ctx_tokens', m.context_length) : '—'}</td>
        <td>${m.capabilities ? m.capabilities.map((c) => html`<span class="cap">${c}</span>`) : html`<span class="muted">${t('models.caps_unknown')}</span>`}</td>
        <td>${m.loaded ? html`<${TrafficLight} level=${m.loaded.size_vram >= m.loaded.size * 0.97 ? 'green' : 'yellow'} label=${t('models.loaded')} />` : html`<span class="muted">—</span>`}</td>
        <td class="row-actions">
          <button type="button" class="btn small" onClick=${() => onPick(m)} disabled=${m.name === active}>${m.name === active ? t('models.active_mark') : t('models.make_active')}</button>
          ${m.loaded ? html`<button type="button" class="btn small" onClick=${() => unloadModels(m.name)}>${t('models.unload')}</button>` : null}
          ${m.kind_source === 'manual' ? html`<button type="button" class="btn small" onClick=${() => setKind(m, null)}>${t('models.kind.reset')}</button>`
            : html`<button type="button" class="btn small" title=${t('models.kind.mark_hint')} onClick=${() => setKind(m, kind === 'llm' ? 'embedding' : 'llm')}>${t(`models.kind.mark_${kind === 'llm' ? 'embedding' : 'llm'}`)}</button>`}
        </td></tr>`)}</tbody></table></div>`}
  </section>`;
}

function expiresIn(iso) {
  const ms = Date.parse(iso) - Date.now();
  if (!Number.isFinite(ms)) return '—';
  if (ms <= 0) return t('models.expires_now');
  const m = Math.round(ms / 60000);
  return m >= 1 ? t('models.expires_min', { n: m }) : t('models.expires_soon');
}

function LoadedCard({ ps }) {
  return html`<section class="card"><h2>${t('models.loaded_now')} <${HelpButton} id="keep_alive" /></h2>
    ${ps.length === 0 ? html`<p class="muted">${t('models.loaded_none')}</p>` : html`
    <div class="table-wrap"><table class="table"><thead><tr><th>${t('models.col.name')}</th><th>${t('models.loaded.vram')}</th>
      <th>${t('models.loaded.ram')}</th><th>${t('models.loaded.until')}</th><th></th></tr></thead>
      <tbody>${ps.map((p) => {
        const frac = p.size ? p.size_vram / p.size : 0;
        return html`<tr key=${p.name}><td><b>${p.name}</b></td>
          <td><${TrafficLight} level=${frac >= 0.97 ? 'green' : frac >= 0.5 ? 'yellow' : 'red'} label=${`${formatBytes(p.size_vram)} (${Math.round(frac * 100)} %)`} /></td>
          <td>${formatBytes(Math.max(0, p.size - p.size_vram))}</td><td>${expiresIn(p.expires_at)}</td>
          <td class="row-actions"><button type="button" class="btn small" onClick=${() => unloadModels(p.name)}>${t('models.unload')}</button></td></tr>`;
      })}</tbody></table></div>
    <div class="row"><button type="button" class="btn" onClick=${() => unloadModels(null)}>${t('models.unload_all')}</button></div>`}
  </section>`;
}

function ServerEnvCard({ status }) {
  const env = useStore((s) => s.settings['ollama.server_env']) || {};
  const spec = useStore((s) => s.paramsSpec);
  const own = status && (status.started_by_app || (status.state !== 'connected' && status.can_start));
  const setVar = (k, v) => saveSetting('ollama.server_env', { ...env, [k]: v });
  const [detected, setDetected] = useState({});
  useEffect(() => { get('/ollama/env').then((r) => setDetected(r.vars)).catch(() => {}); }, [status?.state]);
  const useDetected = () => {
    const kv = detected.OLLAMA_KV_CACHE_TYPE?.value;
    if (['f16', 'q8_0', 'q4_0'].includes(kv)) saveSetting('vram.kv_cache_type', kv);
    const par = Number(detected.OLLAMA_NUM_PARALLEL?.value);
    if (par >= 1) saveSetting('vram.parallel', par);
  };
  return html`<section class="card"><h2>${t('models.server_env')}</h2>
    ${own ? html`<p class="muted">${t('models.server_env.own')}</p>
      <div class="form-grid two">${SERVER_ENV.map(([k, help]) => {
        const rule = spec?.server_env?.[k] || {};
        return html`<label><span class="lbl">${k} <${HelpButton} id=${help} /></span>
          ${rule.type === 'enum' ? html`<select class="input" value=${env[k] || ''} onChange=${(e) => setVar(k, e.target.value)}>
              <option value="">${t('param.auto')}</option>${rule.options.map((o) => html`<option value=${o}>${o}</option>`)}</select>`
            : html`<input class="input" value=${env[k] || ''} placeholder=${t('param.auto')} onChange=${(e) => setVar(k, e.target.value)} />`}</label>`;
      })}</div>`
      : html`<p class="muted">${t('models.server_env.foreign')}</p>
        <ul class="env-list">${SERVER_ENV.map(([k, help]) => html`<li><code>${k}</code> <${HelpButton} id=${help} />
          ${detected[k] ? html` — <b>${detected[k].value}</b> <span class="muted">(${t(`models.env.source.${detected[k].source}`)})</span>` : html` <span class="muted">— ${t('models.env.unset')}</span>`}</li>`)}</ul>
        ${detected.OLLAMA_KV_CACHE_TYPE || detected.OLLAMA_NUM_PARALLEL ? html`<div class="row"><button type="button" class="btn small" onClick=${useDetected}>${t('models.env.use_in_estimate')}</button></div>` : null}`}
  </section>`;
}

export function ModelsPage() {
  const data = useStore((s) => s.modelsData);
  const gpu = useStore((s) => s.gpu);
  const settings = useStore((s) => s.settings);
  const [vram, setVram] = useState(null);
  const [warnings, setWarnings] = useState([]);
  const [busy, setBusy] = useState(false);
  const seq = useRef(0);
  useStore((s) => s.rev);

  const refreshAll = async (full = true) => {
    try { await loadModels(full); } catch { /* статус покажет «не запущена» */ }
    loadGpu();
  };
  useEffect(() => {
    loadSpec().catch(() => {});
    refreshAll();
    const id = setInterval(() => refreshAll(false), 6000);
    return () => clearInterval(id);
  }, []);

  const llm = settings['models.llm'];
  const params = settings['model.params'];
  const parallel = settings['vram.parallel'];
  const kv = settings['vram.kv_cache_type'];
  const overhead = settings['vram.overhead_gb'];
  const connected = data?.ollama?.state === 'connected';
  // оценка VRAM и предупреждения пересчитываются при смене модели/параметров
  useEffect(() => {
    if (!connected) { setVram(null); post('/warnings/check', { mode: 'scan' }).then((r) => setWarnings(r.warnings)).catch(() => {}); return undefined; }
    const my = ++seq.current;
    const timer = setTimeout(async () => {
      try {
        const [w, v] = await Promise.all([
          post('/warnings/check', { mode: 'scan' }),
          llm ? post('/vram/estimate', { model: llm }).catch(() => null) : Promise.resolve(null)]);
        if (my === seq.current) { setWarnings(w.warnings); setVram(v); }
      } catch { /* сервер недоступен */ }
    }, 600);
    return () => clearTimeout(timer);
  }, [llm, JSON.stringify(params), parallel, kv, overhead, connected, data?.models?.length]);

  const models = data?.models || [];
  const pick = (kind, key) => (m) => { saveSetting(key, m.name); toast('success', 'models.toast.active_set', { name: m.name }); };
  return html`<${PageHeader} title=${t('nav.models')} />
    <${ConnectionCard} status=${data?.ollama} busy=${busy} />
    <${GpuCard} gpu=${gpu} />
    <${MemoryCard} />
    ${connected ? html`
      <${ActiveModels} models=${models} />
      <section class="card"><h2>${t('models.params')}</h2>
        <${WarningList} warnings=${warnings} withFixes=${true} />
        <div class="params-layout">
          <${ParamsPanel} />
          <div class="vram-panel"><h3>${t('vram.title')}</h3>
            <div class="form-grid two vram-opts">
              <label><span class="lbl">${t('vram.kv_type')} <${HelpButton} id="kv_cache_type" /></span>
                <select class="input" value=${kv} onChange=${(e) => saveSetting('vram.kv_cache_type', e.target.value)}>
                  ${['f16', 'q8_0', 'q4_0'].map((k) => html`<option value=${k}>${k}</option>`)}</select></label>
              <label><span class="lbl">${t('vram.parallel')} <${HelpButton} id="num_parallel" /></span>
                <input class="input" type="number" min="1" max="64" value=${parallel} onChange=${(e) => saveSetting('vram.parallel', Number(e.target.value))} /></label>
            </div>
            <${VramCard} data=${vram} model=${llm} numCtx=${params?.num_ctx} />
          </div></div>
      </section>
      <${LoadedCard} ps=${data.ps || []} />
      <${ModelsTable} models=${models} kind="llm" active=${llm} onPick=${pick('llm', 'models.llm')} />
      <${ModelsTable} models=${models} kind="embedding" active=${settings['models.embed']} onPick=${pick('embedding', 'models.embed')} />`
      : html`<section class="card"><p class="muted">${t('models.need_connection')}</p><${WarningList} warnings=${warnings} withFixes=${true} /></section>`}
    <${ServerEnvCard} status=${data?.ollama} />`;
}
