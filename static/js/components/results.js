// Результаты полного скана: итог, предупреждения, три вида находок, просмотрщик источника.
import { html, useEffect, useMemo, useState } from '../lib.js';
import { useStore, state, toast } from '../store.js';
import { t, tn } from '../i18n.js';
import { Icon } from '../icons.js';
import { Segmented, CopyButton, saveTextFile, Switch, HelpButton } from './common.js';
import { WarningList } from './warnings.js';
import { ViewerPanel } from './viewerpanel.js';
import { loadScanResult, retryScan, expandToFullScan, markQuoteOk, REF_RE, sourceOf } from '../search-api.js';
import { saveSetting } from '../models-api.js';
import { get, post } from '../api.js';
import { ExportBar } from './exportbar.js';
import { questionTerms } from '../viewer/textmatch.js';

const ACTIVE = ['queued', 'running', 'paused', 'cancelling'];
const MARK = { ok: '✔', near: '◐', bad: '✖' };

function SourceBadges({ f }) {
  if (!f.src) return null;
  return html`<span class="src-badges"><span class=${`cap src-${f.src}`} title=${t(`res.src.${f.src}.desc`)}>${t(`res.src.${f.src}`)}</span>
    ${f.score != null ? html`<span class="muted small-text" title=${t('res.score')}>${t('res.score_value', { v: f.score.toFixed(2) })}</span>` : null}</span>`;
}

function CiteBadges({ f }) {
  if (f.src) return null;
  if (!f.q_ok && !f.q_near && !f.q_bad) return html`<span class="muted small-text">${t('res.no_quotes')}</span>`;
  return html`<span class="cites">
    ${f.q_ok ? html`<span class="cite ok" title=${t('res.cite.ok')}>${MARK.ok} ${f.q_ok}</span>` : null}
    ${f.q_near ? html`<span class="cite near" title=${t('res.cite.near')}>${MARK.near} ${f.q_near}</span>` : null}
    ${f.q_bad ? html`<span class="cite bad" title=${t('res.cite.bad')}>${MARK.bad} ${f.q_bad}</span>` : null}
  </span>`;
}

const pagesOf = (f) => f.where || '';
const verified = (f) => !f.q_bad || Boolean(f.user_ok);

// --- Итоговый ответ ------------------------------------------------------------------------------
function FinalAnswer({ id, res, linked, open }) {
  const text = res.final_text;
  const parts = useMemo(() => {
    const out = [];
    let last = 0;
    for (const m of text.matchAll(REF_RE)) {
      if (m.index > last) out.push({ text: text.slice(last, m.index) });
      out.push({ ref: m[0], name: m[1].trim(), page: Number(m[2]) });
      last = m.index + m[0].length;
    }
    if (last < text.length) out.push({ text: text.slice(last) });
    return out;
  }, [text]);
  const two = res.final && res.final.two_stage;
  return html`<section class="card final-card" aria-label=${t('res.final')}>
    <div class="final-head"><h2>${t('res.final')}</h2>
      <span class="spacer"></span>
      <${CopyButton} text=${() => text} />
    </div>
    <${ExportBar} id=${id} />
    ${res.final && res.final.cites ? html`<p class="muted small-text">${t('res.cites_total', res.final.cites)}</p>` : null}
    ${two ? html`<p class="muted small-text"><${Icon} name="info" size=${14} /> ${t('res.two_stage', { calls: res.final.calls })}</p>` : null}
    <div class="final-text">${parts.map((p) => {
      if (p.text !== undefined) return p.text;
      const src = linked ? sourceOf(res, p.name) : null;
      return src ? html`<button type="button" class="ref-link" title=${t('res.open_source')}
        onClick=${() => open({ md: src.md_path, name: src.name, page: p.page, highlights: [] })}>${p.ref}</button>` : p.ref;
    })}</div>
  </section>`;
}

// --- Баннер предупреждений ------------------------------------------------------------------
function Banner({ id, task, res }) {
  const trunc = res.windows.truncated.length;
  const errs = res.windows.errors.length;
  const finalFailed = (task.errors || []).some((e) => e.key === 'final');
  const bad = res.findings.reduce((n, f) => n + f.q_bad, 0);
  const idle = !ACTIVE.includes(task.state);
  const warnings = (task.warnings || []).filter((w) => !['PROMPT_TRUNCATED', 'CITATIONS_UNVERIFIED'].includes(w.code));
  if (!trunc && !errs && !finalFailed && !bad && !warnings.length) return null;
  return html`<section class="card result-warnings" aria-label=${t('res.warnings')}>
    ${trunc ? html`<div class="rw-row lvl-warn"><${Icon} name="alert" size=${16} /><div class="grow"><b>${t('warn.PROMPT_TRUNCATED.title')}</b>
        <div>${t('warn.PROMPT_TRUNCATED.body', { count: trunc })}</div></div>
        <button type="button" class="btn small" disabled=${!idle} onClick=${() => retryScan(id, 'truncated', 0.5)}>${t('res.retry_truncated')}</button></div>` : null}
    ${errs ? html`<div class="rw-row lvl-error"><${Icon} name="alert" size=${16} /><div class="grow"><b>${t('res.errors_title')}</b>
        <div>${tn('res.errors_body', errs)}</div></div>
        <button type="button" class="btn small" disabled=${!idle} onClick=${() => retryScan(id, 'errors')}>${t('res.retry_errors')}</button></div>` : null}
    ${finalFailed ? html`<div class="rw-row lvl-error"><${Icon} name="alert" size=${16} /><div class="grow"><b>${t('res.final_failed')}</b></div>
        <button type="button" class="btn small" disabled=${!idle} onClick=${() => retryScan(id, 'final')}>${t('res.retry_final')}</button></div>` : null}
    ${bad ? html`<div class="rw-row lvl-warn"><${Icon} name="alert" size=${16} /><div class="grow"><b>${t('warn.CITATIONS_UNVERIFIED.title')}</b>
        <div>${t('warn.CITATIONS_UNVERIFIED.body', { n: bad })}</div></div></div>` : null}
    <${WarningList} warnings=${warnings} />
  </section>`;
}

// --- Находки --------------------------------------------------------------------------------------------
function QuoteList({ f, onMark }) {
  if (!f.quotes || !f.quotes.length) return null;
  return html`<ul class="quotes">${f.quotes.map((q) => html`<li class=${`quote ${q.status}`}><span class="qmark" title=${t(`res.cite.${q.status}`)}>${MARK[q.status]}</span> <span>${q.text}</span></li>`)}</ul>
    ${f.q_bad && onMark ? html`<div class="quote-ok-row">${f.user_ok ? html`<span class="muted small-text">${t('res.quote_ok_marked')}</span>` : null}
      <button type="button" class="btn small linklike" title=${t('res.quote_ok_hint')} onClick=${() => onMark(f, !f.user_ok)}>${f.user_ok ? t('res.quote_ok_undo') : t('res.quote_ok')}</button></div>` : null}`;
}

function openArgs(res, f, hl) {
  const src = res.docs.find((d) => d.md_path === f.md_path) || sourceOf(res, f.doc);
  return { md: f.md_path, name: f.doc, page: f.page_lo || undefined, pageHi: f.page_hi || undefined, highlights: !hl ? [] : (f.terms && f.terms.length ? f.terms : f.quotes.filter((q) => q.status !== 'bad').map((q) => q.text)), src };
}

function FindingCard({ f, res, linked, open, onMark }) {
  const [full, setFull] = useState(false);
  const long = f.text.length > 700;
  const where = pagesOf(f);
  return html`<article class=${`finding${f.q_bad ? ' unverified' : ''}`}>
    <header class="finding-head">
      ${linked ? html`<button type="button" class="ref-link" title=${t('res.open_source')} onClick=${() => open(openArgs(res, f, true))}>[${f.doc}${where ? `, ${where}` : ''}]</button>`
        : html`<b class="ref">[${f.doc}${where ? `, ${where}` : ''}]</b>`}
      <${CiteBadges} f=${f} /><${SourceBadges} f=${f} /><span class="spacer"></span><span class="muted small-text">${f.model || ''}</span>
    </header>
    <div class=${`finding-text${long && !full ? ' clamp' : ''}`}>${f.text}</div>
    ${long ? html`<button type="button" class="btn small linklike" onClick=${() => setFull(!full)}>${full ? t('res.collapse') : t('res.expand')}</button>` : null}
    <${QuoteList} f=${f} onMark=${onMark} />
  </article>`;
}

function Feed({ list, res, linked, open, onMark }) {
  if (!list.length) return html`<p class="muted pad">${t('res.empty_filtered')}</p>`;
  return html`<div class="feed">${list.map((f) => html`<${FindingCard} f=${f} res=${res} linked=${linked} open=${open} onMark=${onMark} key=${f.id} />`)}</div>`;
}

const COLS = [['doc', 'res.col.doc'], ['page', 'res.col.pages'], ['text', 'res.col.finding'], ['cites', 'res.col.cites'], ['model', 'res.col.model']];

function Table({ list, res, open }) {
  const [sort, setSort] = useState({ key: 'doc', dir: 1 });
  const [group, setGroup] = useState(false);
  const [sel, setSel] = useState(new Set());
  const rows = useMemo(() => {
    const val = (f) => ({ doc: f.doc, page: f.page_lo ?? 1e9, text: f.text, cites: f.q_bad * 1000 - f.q_ok, model: f.model || '' })[sort.key];
    const out = [...list].sort((a, b) => {
      const x = val(a); const y = val(b);
      return (x < y ? -1 : x > y ? 1 : 0) * sort.dir || (a.doc_idx - b.doc_idx) || (a.idx - b.idx);
    });
    return out;
  }, [list, sort]);
  const toggle = (id) => { const n = new Set(sel); if (n.has(id)) n.delete(id); else n.add(id); setSel(n); };
  const picked = rows.filter((f) => sel.has(f.id));
  const tsv = () => (picked.length ? picked : rows).map((f) => [f.doc, f.where, f.text.replace(/\s+/g, ' '), `${MARK.ok}${f.q_ok} ${MARK.near}${f.q_near} ${MARK.bad}${f.q_bad}`, f.model || ''].join('\t')).join('\n');
  const head = (k, key) => html`<th scope="col" aria-sort=${sort.key === k ? (sort.dir > 0 ? 'ascending' : 'descending') : 'none'}>
    <button type="button" class="th-btn" onClick=${() => setSort({ key: k, dir: sort.key === k ? -sort.dir : 1 })}>${t(key)}${sort.key === k ? (sort.dir > 0 ? ' ▲' : ' ▼') : ''}</button></th>`;
  let lastDoc = null;
  return html`<div>
    <div class="toolbar"><${Switch} checked=${group} onChange=${setGroup} label=${t('res.group_by_doc')} />
      <${CopyButton} text=${tsv} label=${picked.length ? t('res.copy_selected', { n: picked.length }) : t('res.copy_all')} /></div>
    <div class="table-wrap"><table class="table results-table"><thead><tr><th><input type="checkbox" aria-label=${t('res.select_all')} checked=${picked.length === rows.length && rows.length > 0}
        onChange=${(e) => setSel(e.target.checked ? new Set(rows.map((f) => f.id)) : new Set())} /></th>${COLS.map(([k, key]) => head(k, key))}</tr></thead>
      <tbody>${rows.map((f) => {
        const hdr = group && f.doc !== lastDoc ? html`<tr class="group-row"><td colspan="6"><b>${f.doc}</b></td></tr>` : null;
        lastDoc = f.doc;
        return html`${hdr}<tr key=${f.id} class=${f.q_bad ? 'row-flag' : ''}>
          <td><input type="checkbox" checked=${sel.has(f.id)} aria-label=${t('res.select_row')} onChange=${() => toggle(f.id)} /></td>
          <td>${f.doc}</td>
          <td class="nowrap"><button type="button" class="ref-link" onClick=${() => open(openArgs(res, f, true))}>${f.where || '—'}</button></td>
          <td class="cell-text">${f.text}</td><td class="nowrap"><${CiteBadges} f=${f} /></td><td class="muted">${f.model || ''}</td></tr>`;
      })}</tbody></table></div></div>`;
}

// --- Страница результатов -------------------------------------------------------------------------
export function ScanResults({ id }) {
  const task = useStore((s) => s.tasks[id]);
  const res = useStore((s) => s.scan[id]);
  const view = useStore((s) => s.settings['ui.results_view']) || 'linked';
  useStore((s) => s.rev);
  const [filter, setFilter] = useState({ q: '', doc: '', hideBad: false });
  const [target, setTarget] = useState(null);
  const finishedKey = task ? `${task.state}:${task.finished || ''}` : '';
  useEffect(() => { loadScanResult(id).catch(() => {}); }, [id, finishedKey]);
  const [qstats, setQstats] = useState([]);
  const [recall, setRecall] = useState(null);
  const [recallBusy, setRecallBusy] = useState(false);
  const marked = res ? res.findings.filter((f) => f.user_ok).length : 0;
  useEffect(() => { get('/search/quote-stats').then((r) => setQstats(r.models.filter((m) => m.false_flags > 0))).catch(() => {}); }, [id, marked]);
  useEffect(() => { setTarget(null); }, [id]);
  const list = useMemo(() => {
    if (!res) return [];
    const q = filter.q.trim().toLowerCase();
    return res.findings.filter((f) => (!filter.doc || f.doc === filter.doc) && (!filter.hideBad || verified(f))
      && (!q || f.text.toLowerCase().includes(q) || f.doc.toLowerCase().includes(q)));
  }, [res, filter]);
  if (!task || !res) return null;
  const linked = view === 'linked';
  const docs = [...new Set(res.findings.map((f) => f.doc))];
  const open = (a) => setTarget({ md: a.md, name: a.name, page: a.page, pageHi: a.pageHi, highlights: a.highlights, terms: questionTerms(task.params?.question || '', t('viewer.stopwords').split(',')), key: Date.now() });
  const running = ACTIVE.includes(task.state);
  const checkHybrid = async () => {                  // сколько окон с находками пропустил бы гибрид
    setRecallBusy(true);
    try { setRecall(await post(`/search/${id}/hybrid-recall`, {})); }
    catch (e) { toast('error', 'toast.command_failed', { reason: e.detail?.message || e.message }); }
    setRecallBusy(false);
  };
  const mark = (f, ok) => markQuoteOk(id, f, ok).catch((e) => toast('error', 'toast.command_failed', { reason: e.detail?.message || e.message }));
  const q = res.findings.reduce((a, f) => ({ ok: a.ok + f.q_ok, near: a.near + f.q_near, bad: a.bad + f.q_bad }), { ok: 0, near: 0, bad: 0 });
  return html`<div class=${`results${target ? ' with-viewer' : ''}`}>
    <div class="results-main">
      ${!res.final_text && res.findings.length && !running ? html`<section class="card"><${ExportBar} id=${id} /></section>` : null}
      ${res.final_text ? html`<${FinalAnswer} id=${id} res=${res} linked=${linked} open=${open} />`
        : !running && res.has_result && !res.findings.length ? html`<section class="card"><p>${t('res.nothing')}</p></section>` : null}
      ${res.stat && res.stat.hybrid && res.stat.hybrid.possible ? html`<section class="card hybrid-note"><${Icon} name="info" size=${16} /> ${t('res.hybrid_selected', { selected: res.stat.hybrid.selected, possible: res.stat.hybrid.possible })} <span class="muted">${t('rag.hybrid_risk')}</span></section>` : null}
      <${Banner} id=${id} task=${task} res=${res} />
      ${recall ? html`<section class="card hybrid-note"><h3>${t('res.hybrid_recall_title')}</h3>
        <p>${t('res.hybrid_recall', { covered: recall.covered, total: recall.found_windows, pct: recall.recall_pct ?? 0, selected: recall.selected, possible: recall.possible, savings: recall.savings_pct })}</p>
        ${recall.missed.length ? html`<details class="adv-details"><summary>${t('res.hybrid_missed', { n: recall.missed.length })}</summary>
          <ul>${recall.missed.map((m, i) => html`<li key=${i}><b>[${m.doc}${m.where ? `, ${m.where}` : ''}]</b> ${m.text}</li>`)}</ul></details>` : html`<p class="muted">${t('res.hybrid_none_missed')}</p>`}
        <button type="button" class="btn small" onClick=${() => setRecall(null)}>${t('common.close')}</button></section>` : null}
      <section class="card">
        <div class="res-head"><h2>${t('res.findings')} <span class="muted">(${list.length}${list.length !== res.findings.length ? ` / ${res.findings.length}` : ''})</span></h2>
          ${q.ok + q.near + q.bad ? html`<span class="muted">${t('res.cites_total', { ok: q.ok, near: q.near, bad: q.bad })}</span>` : null}
          ${qstats.length ? html`<span class="muted small-text" title=${t('res.false_flags_hint')}>${qstats.map((m) => t('res.false_flags', { model: m.model, n: m.false_flags, total: m.flagged, pct: m.false_pct })).join(' · ')}</span>` : null}
          <span class="spacer"></span>
          ${(task.params?.mode || 'scan') === 'scan' && !running && res.findings.length ? html`<button type="button" class="btn small" disabled=${recallBusy}
            title=${t('res.hybrid_check_hint')} onClick=${checkHybrid}>${t('res.hybrid_check')}</button>` : null}
          ${['rag', 'hybrid', 'words'].includes(task.params?.mode) && !running ? html`<button type="button" class="btn small" onClick=${() => expandToFullScan(id)}
            title=${t('res.expand_full_hint')}>${t('res.expand_full')}</button>` : null}
          <${Segmented} value=${view} ariaLabel=${t('res.view')} onChange=${(v) => saveSetting('ui.results_view', v)}
            options=${[{ value: 'feed', label: t('res.view.feed') }, { value: 'table', label: t('res.view.table') }, { value: 'linked', label: t('res.view.linked') }]} />
          <${HelpButton} id="results_view" /></div>
        <div class="toolbar">
          <input type="search" class="input" placeholder=${t('res.search')} aria-label=${t('res.search')} value=${filter.q} onInput=${(e) => setFilter({ ...filter, q: e.target.value })} />
          <select class="input" aria-label=${t('res.col.doc')} value=${filter.doc} onChange=${(e) => setFilter({ ...filter, doc: e.target.value })}>
            <option value="">${t('res.all_docs')}</option>${docs.map((d) => html`<option value=${d}>${d}</option>`)}</select>
          <${Switch} checked=${filter.hideBad} onChange=${(v) => setFilter({ ...filter, hideBad: v })} label=${t('res.hide_unverified')} />
        </div>
        ${res.findings.length === 0 ? html`<p class="muted pad">${running ? t('res.waiting') : t('res.nothing')}</p>`
          : view === 'table' ? html`<${Table} list=${list} res=${res} open=${open} />`
            : html`<${Feed} list=${list} res=${res} linked=${linked} open=${open} onMark=${mark} />`}
      </section>
    </div>
    ${target ? html`<${ViewerPanel} key=${target.key} target=${target} onClose=${() => setTarget(null)} />` : null}
  </div>`;
}
