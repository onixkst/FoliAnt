// Результат сравнения двух моделей (п. 8.6 ТЗ): метрики, согласие по окнам, итоги рядом, окна в две колонки.
import { html, useEffect, useMemo, useState } from '../lib.js';
import { useStore, toast } from '../store.js';
import { t } from '../i18n.js';
import { get, post } from '../api.js';
import { Icon } from '../icons.js';
import { formatDuration } from '../format.js';
import { CopyButton, HelpButton, saveTextFile } from './common.js';
import { ViewerPanel } from './viewerpanel.js';
import { ScanResults } from './results.js';
import { loadScanResult } from '../search-api.js';

const ACTIVE = ['queued', 'running', 'paused', 'cancelling'];
const CLASSES = ['both', 'only_a', 'only_b', 'none', 'error'];
const MARK = { ok: '✔', near: '◐', bad: '✖' };

const val = (v, fmt) => (v === null || v === undefined ? '—' : fmt ? fmt(v) : v);

function Metrics({ rep }) {
  const A = rep.metrics.A; const B = rep.metrics.B;
  const rows = [
    ['windows', (m) => m.windows], ['found', (m) => m.found],
    ['seconds', (m) => val(m.seconds, (x) => formatDuration(x))], ['sec_per_window', (m) => val(m.sec_per_window, (x) => `${x} ${t('time.s')}`)],
    ['tokens_per_s', (m) => val(m.tokens_per_s)], ['final_seconds', (m) => val(m.final_seconds, (x) => formatDuration(x))],
    ['verified_pct', (m) => val(m.verified_pct, (x) => `${x} %`)],
    ['quotes', (m) => `${MARK.ok} ${m.quotes.ok}  ${MARK.near} ${m.quotes.near}  ${MARK.bad} ${m.quotes.bad}`],
    ['truncated', (m) => m.truncated], ['errors', (m) => m.errors]];
  return html`<table class="table cmp-metrics"><thead><tr><th>${t('cmp.metric')}</th><th>A · <span class="mono">${A.model}</span></th><th>B · <span class="mono">${B.model}</span></th></tr></thead>
    <tbody>${rows.map(([k, f]) => html`<tr key=${k}><td>${t(`cmp.m.${k}`)}</td><td>${f(A)}</td><td>${f(B)}</td></tr>`)}</tbody></table>`;
}

function Agreement({ ag }) {
  const total = Math.max(1, ag.total);
  const label = { both: 'cmp.cls.both', only_a: 'cmp.cls.only_a', only_b: 'cmp.cls.only_b', none: 'cmp.cls.none', error: 'cmp.cls.error' };
  return html`<div class="cmp-agree">
    <div class="cmp-bar" role="img" aria-label=${t('cmp.agreement')}>${CLASSES.map((c) => (ag[c] ? html`<span class=${`seg-${c}`} ref=${(el) => el && el.style.setProperty('--w', `${(100 * ag[c]) / total}%`)} title=${`${t(label[c])}: ${ag[c]}`}></span>` : null))}</div>
    <ul class="cmp-legend">${CLASSES.map((c) => html`<li key=${c}><span class=${`swatch sw-${c}`}></span> ${t(label[c])}: <b>${ag[c]}</b></li>`)}</ul>
    <p class="muted">${t('cmp.disagree', { pct: ag.disagree_pct })}${ag.avg_similarity !== null ? ` · ${t('cmp.similarity', { pct: Math.round(ag.avg_similarity * 100) })}` : ''}</p></div>`;
}

function Finals({ id, rep, canUse, onUsed }) {
  const use = async (side) => {
    try { await post(`/search/${id}/compare/use`, { side }); toast('success', 'cmp.used', { side }); onUsed(); }
    catch (e) { toast('error', 'toast.command_failed', { reason: e.detail?.message || e.message }); }
  };
  return html`<div class="cmp-finals">${['A', 'B'].map((side) => {
    const m = rep.metrics[side];
    return html`<section class=${`card cmp-final${rep.used === side ? ' chosen' : ''}`} key=${side}>
      <div class="final-head"><h3>${t('cmp.final_of', { side })} <span class="muted mono small-text">${m.model}</span></h3><span class="spacer"></span>
        ${rep.used === side ? html`<span class="cap flag-ok">${t('cmp.chosen')}</span>` : null}</div>
      ${m.final_text ? html`<div class="final-text">${m.final_text}</div>` : html`<p class="muted">${t('cmp.no_final')}</p>`}
      <div class="row"><button type="button" class="btn small primary" disabled=${!canUse || (!m.found)} onClick=${() => use(side)}>${t('cmp.use', { side })}</button>
        ${m.final_text ? html`<${CopyButton} text=${() => m.final_text} />` : null}</div></section>`;
  })}</div>`;
}

function WindowRow({ w, open }) {
  const [show, setShow] = useState(false);
  const side = (s, d) => (d === null ? html`<span class="muted">—</span>` : html`<div class="cmp-side">
    <div class="small-text muted">${d.status === 'error' ? html`<span class="err-text">${t('cmp.status.error')}</span>` : t(`cmp.status.${d.found === false ? 'none' : d.status}`)}
      · ${d.seconds ? `${d.seconds.toFixed(1)} ${t('time.s')}` : ''}${d.truncated ? html` · <span class="err-text">${t('cmp.truncated')}</span>` : null}
      ${d.q_ok + d.q_near + d.q_bad ? html` · ${MARK.ok}${d.q_ok} ${MARK.near}${d.q_near} ${MARK.bad}${d.q_bad}` : null}</div>
    <div class=${`finding-text${d.text && d.text.length > 500 && !show ? ' clamp' : ''}`}>${d.text || (d.error ? d.error : '—')}</div></div>`);
  return html`<article class=${`cmp-window cls-${w.cls}`}>
    <header class="finding-head">
      <button type="button" class="ref-link" disabled=${!w.md_path} onClick=${() => open(w)}>[${w.doc}${w.where ? `, ${w.where}` : ''}]</button>
      <span class=${`cap cmp-cls-${w.cls}`}>${t(`cmp.cls.${w.cls}`)}</span>
      ${w.similarity !== null ? html`<span class="muted small-text">${t('cmp.sim_value', { pct: Math.round(w.similarity * 100) })}</span>` : null}
      <span class="spacer"></span><button type="button" class="btn small linklike" onClick=${() => setShow(!show)}>${show ? t('res.collapse') : t('res.expand')}</button></header>
    <div class="cmp-cols"><div><h4>A</h4>${side('A', w.A && { ...w.A, found: w.A.text !== '' })}</div><div><h4>B</h4>${side('B', w.B && { ...w.B, found: w.B.text !== '' })}</div></div>
  </article>`;
}

export function CompareResults({ id }) {
  const task = useStore((s) => s.tasks[id]);
  useStore((s) => s.rev);
  const [rep, setRep] = useState(null);
  const [filter, setFilter] = useState('all');
  const [target, setTarget] = useState(null);
  const reload = () => get(`/search/${id}/compare`).then(setRep).catch(() => {});
  const stateKey = task ? `${task.state}:${task.finished || ''}` : '';
  useEffect(() => { reload(); }, [id, stateKey]);
  const running = task && ACTIVE.includes(task.state);
  useEffect(() => {
    if (!running) return undefined;
    const timer = setInterval(reload, 4000);
    return () => clearInterval(timer);
  }, [id, running]);
  const list = useMemo(() => (rep ? rep.windows.filter((w) => filter === 'all' || w.cls === filter) : []), [rep, filter]);
  if (!task || !rep) return null;
  const exportMd = async () => {
    try { const r = await get(`/search/${id}/compare/export`); saveTextFile(r.filename, r.text); }
    catch (e) { toast('error', 'toast.command_failed', { reason: e.detail?.message || e.message }); }
  };
  const open = (w) => setTarget({ md: w.md_path, name: w.doc, page: w.page_lo || undefined, pageHi: w.page_hi || undefined, highlights: [], key: Date.now() });
  const usedOnPage = Boolean(rep.used);
  return html`<div class=${`results${target ? ' with-viewer' : ''}`}><div class="results-main">
    <section class="card"><div class="final-head"><h2>${t('cmp.title')} <${HelpButton} id="compare_models" /></h2><span class="spacer"></span>
        <button type="button" class="btn small" onClick=${exportMd}><${Icon} name="download" size=${14} /> ${t('cmp.export')}</button></div>
      <${Metrics} rep=${rep} /></section>
    <section class="card"><h3>${t('cmp.agreement')}</h3><${Agreement} ag=${rep.agreement} /></section>
    <${Finals} id=${id} rep=${rep} canUse=${!running} onUsed=${() => { reload(); loadScanResult(id).catch(() => {}); }} />
    <section class="card"><div class="res-head"><h2>${t('cmp.windows')} <span class="muted">(${list.length}${list.length !== rep.windows.length ? ` / ${rep.windows.length}` : ''})</span></h2>
        <span class="spacer"></span>
        <div class="chips">${['all', ...CLASSES].map((c) => html`<label class=${`chip${filter === c ? ' active' : ''}`} key=${c}><input type="radio" name="cmp-filter" checked=${filter === c} onChange=${() => setFilter(c)} />
          ${c === 'all' ? t('cmp.filter_all') : `${t(`cmp.cls.${c}`)} (${rep.agreement[c]})`}</label>`)}</div></div>
      ${list.length ? html`<div class="feed">${list.map((w) => html`<${WindowRow} w=${w} open=${open} key=${`${w.doc_idx}:${w.idx}`} />`)}</div>`
        : html`<p class="muted pad">${running ? t('cmp.waiting') : t('res.empty_filtered')}</p>`}</section>
    ${usedOnPage ? html`<section class="card"><p><${Icon} name="info" size=${16} /> ${t('cmp.used_note', { side: rep.used })}</p></section><${ScanResults} id=${id} />` : null}
  </div>${target ? html`<${ViewerPanel} key=${target.key} target=${target} onClose=${() => setTarget(null)} />` : null}</div>`;
}
