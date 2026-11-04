// Встроенный просмотрщик PDF на pdf.js (п. 9.4 ТЗ): страница за страницей, масштаб, поиск по тексту, подсветка цитат.
// Файлы pdf.js лежат в static/vendor/pdfjs, PDF отдаёт локальный сервер с поддержкой Range.
import { html, useEffect, useRef, useState } from '../lib.js';
import { t } from '../i18n.js';
import { Icon } from '../icons.js';
import { findRanges, buildPageText, splitByItems } from './textmatch.js';

const BASE = '/vendor/pdfjs/';
const ZOOM_STEPS = [0.5, 0.75, 1, 1.25, 1.5, 2, 3];
let libPromise = null;

export function loadPdfjs() {
  if (!libPromise) {
    libPromise = import(`${BASE}pdf.min.mjs`).then((m) => {
      m.GlobalWorkerOptions.workerSrc = `${BASE}pdf.worker.min.mjs`;
      return m;
    });
    libPromise.catch(() => { libPromise = null; });
  }
  return libPromise;
}

async function openDocument(lib, docId) {
  const task = lib.getDocument({
    url: `/api/viewer/pdf/${docId}`,
    cMapUrl: `${BASE}cmaps/`, cMapPacked: true,
    standardFontDataUrl: `${BASE}standard_fonts/`,
    wasmUrl: `${BASE}wasm/`, iccUrl: `${BASE}iccs/`,
    isEvalSupported: false,           // CSP запрещает eval; WebAssembly разрешён отдельно
    enableXfa: false,
  });
  return task.promise;
}

// Текст страницы (для поиска по всему документу), кэш по номеру
async function pageItems(pdf, cache, n) {
  if (!cache.has(n)) {
    const p = await pdf.getPage(n);
    const tc = await p.getTextContent();
    cache.set(n, tc.items.filter((i) => typeof i.str === 'string').map((i) => i.str));
  }
  return cache.get(n);
}

function markItem(div, str, parts) {
  // div содержит единственный текстовый узел; заменяем его кусками с <mark>
  const cuts = parts.map((p) => [p.from, p.to]).sort((a, b) => a[0] - b[0]);
  div.textContent = '';
  let pos = 0;
  for (const [a, b] of cuts) {
    if (a > pos) div.append(str.slice(pos, a));
    const m = document.createElement('mark');
    m.className = 'pdf-hit';
    m.textContent = str.slice(a, b);
    div.append(m);
    pos = b;
  }
  if (pos < str.length) div.append(str.slice(pos));
}

function applyHighlights(textLayer, queries) {
  const items = textLayer.textContentItemsStr;
  const divs = textLayer.textDivs;
  if (!items || !divs || !queries.length) return 0;
  const { text, offsets } = buildPageText(items);
  const ranges = queries.flatMap((q) => findRanges(text, q));
  const parts = splitByItems(ranges, items, offsets);
  const byItem = new Map();
  for (const p of parts) byItem.set(p.item, [...(byItem.get(p.item) || []), p]);
  for (const [i, ps] of byItem) if (divs[i]) markItem(divs[i], items[i], ps);
  return byItem.size;
}

export function PdfViewer({ docId, page, pageHi, highlights = [], onFailed }) {
  const [pdf, setPdf] = useState(null);
  const [num, setNum] = useState(page || 1);
  const [zoom, setZoom] = useState('fit');
  const [query, setQuery] = useState('');
  const [status, setStatus] = useState('loading');
  const [hits, setHits] = useState(null);
  const [width, setWidth] = useState(0);
  const box = useRef(null);
  const canvas = useRef(null);
  const layer = useRef(null);
  const cache = useRef(new Map());
  const token = useRef(0);
  const numPages = pdf ? pdf.numPages : 0;

  useEffect(() => {                                           // открыть документ
    let alive = true;
    cache.current = new Map();
    setPdf(null); setStatus('loading');
    loadPdfjs().then((lib) => openDocument(lib, docId)).then((doc) => {
      if (alive) { setPdf(doc); setStatus('ready'); } else doc.destroy();
    }).catch((e) => { if (alive) { setStatus('error'); onFailed && onFailed(e); } });
    return () => { alive = false; };
  }, [docId]);

  useEffect(() => { if (page) setNum(page); }, [page, docId]);   // переход на страницу извне

  useEffect(() => {                                           // ширина панели для «по ширине»
    if (!box.current || typeof ResizeObserver === 'undefined') return undefined;
    const ro = new ResizeObserver((es) => setWidth(Math.round(es[0].contentRect.width)));
    ro.observe(box.current);
    return () => ro.disconnect();
  }, []);

  const queries = [...highlights, ...(query.trim().length >= 2 ? [query.trim()] : [])];
  const qkey = JSON.stringify(queries);
  useEffect(() => {                                           // нарисовать страницу
    if (!pdf || !canvas.current || !layer.current || num < 1 || num > pdf.numPages) return undefined;
    const my = ++token.current;
    let renderTask = null;
    (async () => {
      const p = await pdf.getPage(num);
      const base = p.getViewport({ scale: 1 });
      const avail = Math.max(240, (width || 700) - 28);
      const scale = zoom === 'fit' ? Math.min(4, avail / base.width) : zoom;
      const viewport = p.getViewport({ scale });
      const ratio = window.devicePixelRatio || 1;
      const cv = canvas.current;
      cv.width = Math.floor(viewport.width * ratio); cv.height = Math.floor(viewport.height * ratio);
      cv.style.width = `${Math.floor(viewport.width)}px`; cv.style.height = `${Math.floor(viewport.height)}px`;
      const ctx = cv.getContext('2d');
      renderTask = p.render({ canvasContext: ctx, viewport, transform: ratio !== 1 ? [ratio, 0, 0, ratio, 0, 0] : null });
      const lib = await loadPdfjs();
      const host = layer.current;
      host.textContent = '';
      host.style.setProperty('--total-scale-factor', String(scale));
      host.style.setProperty('--scale-factor', String(scale));
      const tl = new lib.TextLayer({ textContentSource: p.streamTextContent(), container: host, viewport });
      await Promise.all([renderTask.promise, tl.render()]);
      if (token.current !== my) return;
      const n = applyHighlights(tl, queries);
      setHits(queries.length ? n : null);
      // фрагмент занимает несколько страниц, а слова встречаются дальше: переходим к первой странице с подсветкой
      if (highlights.length && n === 0 && pageHi && num < pageHi && num >= (page || 1)) { setNum(num + 1); return; }
      const first = host.querySelector('mark.pdf-hit');
      if (first && box.current && highlights.length) first.scrollIntoView({ block: 'center', inline: 'nearest' });
      setStatus('ready');
    })().catch((e) => {
      if (e && e.name === 'RenderingCancelledException') return;
      if (token.current === my) setStatus('error');
    });
    return () => { if (renderTask) renderTask.cancel(); };
  }, [pdf, num, zoom, width, qkey]);

  const go = (n) => setNum(Math.max(1, Math.min(numPages || 1, n)));
  const zoomBy = (dir) => {
    const cur = zoom === 'fit' ? ZOOM_STEPS.find((z) => z >= 1) : zoom;
    const i = ZOOM_STEPS.indexOf(cur);
    setZoom(ZOOM_STEPS[Math.max(0, Math.min(ZOOM_STEPS.length - 1, (i < 0 ? 2 : i) + dir))]);
  };
  const findNext = async (dir) => {                           // следующая страница, где есть слово
    const q = query.trim();
    if (!pdf || q.length < 2) return;
    setStatus('searching');
    for (let step = 1; step <= pdf.numPages; step += 1) {
      const n = ((num - 1 + dir * step + pdf.numPages * 2) % pdf.numPages) + 1;
      const items = await pageItems(pdf, cache.current, n);
      const { text } = buildPageText(items);
      if (findRanges(text, q).length) { setNum(n); setStatus('ready'); return; }
    }
    setStatus('ready'); setHits(0);
  };

  return html`<div class="pdf-viewer">
    <div class="pdf-bar">
      <button type="button" class="icon-btn" aria-label=${t('viewer.prev')} title=${t('viewer.prev')} disabled=${num <= 1} onClick=${() => go(num - 1)}><${Icon} name="left" size=${16} /></button>
      <input class="input pdf-page" type="number" min="1" max=${numPages || 1} value=${num} aria-label=${t('viewer.page')}
        onChange=${(e) => go(Number(e.target.value) || 1)} />
      <span class="muted">${t('viewer.of', { n: numPages || '…' })}</span>
      <button type="button" class="icon-btn" aria-label=${t('viewer.next')} title=${t('viewer.next')} disabled=${num >= numPages} onClick=${() => go(num + 1)}><${Icon} name="right" size=${16} /></button>
      <span class="sep"></span>
      <button type="button" class="btn small" aria-label=${t('viewer.zoom_out')} title=${t('viewer.zoom_out')} onClick=${() => zoomBy(-1)}>−</button>
      <button type="button" class=${`btn small${zoom === 'fit' ? ' active' : ''}`} onClick=${() => setZoom('fit')}>${zoom === 'fit' ? t('viewer.fit') : `${Math.round(zoom * 100)} %`}</button>
      <button type="button" class="btn small" aria-label=${t('viewer.zoom_in')} title=${t('viewer.zoom_in')} onClick=${() => zoomBy(1)}>+</button>
      <span class="sep"></span>
      <input class="input pdf-find" type="search" placeholder=${t('viewer.find')} aria-label=${t('viewer.find')} value=${query}
        onInput=${(e) => setQuery(e.target.value)} onKeyDown=${(e) => { if (e.key === 'Enter') findNext(e.shiftKey ? -1 : 1); }} />
      <button type="button" class="icon-btn" aria-label=${t('viewer.find_next')} title=${t('viewer.find_next')} onClick=${() => findNext(1)}><${Icon} name="search" size=${16} /></button>
      ${hits === 0 && queries.length ? html`<span class="muted small-text">${t('viewer.no_hits')}</span>` : null}
    </div>
    <div class="pdf-scroll" ref=${box}>
      ${status === 'error' ? html`<div class="pdf-msg err-text">${t('viewer.error')}</div>` : null}
      ${status === 'loading' ? html`<div class="pdf-msg muted">${t('viewer.loading')}</div>` : null}
      <div class="pdf-page-wrap" data-page=${num} data-status=${status}>
        <canvas ref=${canvas} class="pdf-canvas"></canvas>
        <div ref=${layer} class="textLayer"></div>
      </div>
    </div>
  </div>`;
}
