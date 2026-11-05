// Сопоставление цитаты с текстом страницы для подсветки. Чистые функции без DOM — проверяются в Node.
// Нормализация та же, что при проверке цитат на сервере (app/scan/citations.py): регистр, ё→е, пробелы, мягкие
// переносы, дефисные переносы строк, markdown-символы и кавычки.
const DROP = new Set(['\\', '*', '_', '#', '`', '|', '>', '~', '[', ']', '­']);
const QUOTES = new Set(['«', '»', '“', '”', '„', '"', "'"]);
const YO = String.fromCharCode(0x451);   // «ё» и «е»: коды, чтобы в коде не было букв интерфейса
const YE = String.fromCharCode(0x435);
const MIN_CHUNK = 24;
const MAX_WORDS = 12;

// Нормализованный текст и карта «позиция в нормализованном → позиция в исходном».
export function normalizeMap(text) {
  const out = [];
  const map = [];
  const s = String(text ?? '');
  for (let i = 0; i < s.length; i += 1) {
    let c = s[i];
    if ((c === '­' || c === '\n') && out.length >= 2 && out[out.length - 1] === '-' && /\p{L}/u.test(out[out.length - 2])) {
      out.pop(); map.pop();                      // «умол-⏎чанию» → «умолчанию»
      if (c === '\n') continue;
    }
    if (DROP.has(c)) continue;
    if (QUOTES.has(c)) c = ' ';
    if (/\s/u.test(c)) c = ' ';
    c = c.toLowerCase();
    if (c === YO) c = YE;
    if (c === ' ' && (out.length === 0 || out[out.length - 1] === ' ')) continue;
    out.push(c); map.push(i);
  }
  while (out.length && out[out.length - 1] === ' ') { out.pop(); map.pop(); }
  return { norm: out.join(''), map };
}

function locateAll(hay, q) {
  const res = [];
  if (!q) return res;
  let from = 0;
  for (;;) {
    const k = hay.norm.indexOf(q, from);
    if (k < 0) break;
    res.push([hay.map[k], hay.map[k + q.length - 1] + 1]);
    from = k + q.length;
  }
  return res;
}

export function mergeRanges(ranges, gap = 0) {
  const sorted = ranges.filter((r) => r[1] > r[0]).sort((a, b) => a[0] - b[0]);
  const out = [];
  for (const r of sorted) {
    const last = out[out.length - 1];
    if (last && r[0] <= last[1] + gap) last[1] = Math.max(last[1], r[1]);
    else out.push([r[0], r[1]]);
  }
  return out;
}

// Диапазоны [start, end) в исходном тексте, соответствующие `needle`.
// Полное совпадение → части с многоточием → крупные куски цитаты (для «почти» подтверждённых цитат) → ничего.
export function findRanges(text, needle) {
  const hay = normalizeMap(text);
  const nd = normalizeMap(needle).norm;
  if (!nd) return [];
  let r = locateAll(hay, nd);
  if (r.length) return mergeRanges(r);
  const parts = nd.split(/…|\.{3,}/).map((p) => p.trim()).filter((p) => p.length >= 8);
  if (parts.length > 1) {
    r = parts.flatMap((p) => locateAll(hay, p));
    if (r.length) return mergeRanges(r);
  }
  if (nd.length >= MIN_CHUNK * 2) {              // кусками: начало, конец и середина цитаты
    const size = Math.max(MIN_CHUNK, Math.floor(nd.length / 3));
    const starts = new Set([0, Math.max(0, nd.length - size), Math.floor((nd.length - size) / 2)]);
    for (const st of starts) r = r.concat(locateAll(hay, nd.slice(st, st + size).trim()).slice(0, 1));
    if (r.length) return mergeRanges(r, 2);
  }
  const words = [...new Set(nd.split(' ').filter((w) => w.length >= 6))].slice(0, MAX_WORDS);   // последняя мера — редкие слова
  if (words.length >= 2) {
    r = words.flatMap((w) => locateAll(hay, w).slice(0, 3));
    return mergeRanges(r);
  }
  return nd.length >= 3 ? mergeRanges(locateAll(hay, nd)) : [];
}

// Текст страницы из элементов текстового слоя pdf.js: склеиваем через пробел, но слово, перенесённое дефисом, — без него.
export function buildPageText(items) {
  let text = '';
  const offsets = [];
  items.forEach((str, i) => {
    offsets.push(text.length);
    text += str;
    const next = items[i + 1];
    if (next === undefined) return;
    if (/\p{L}-$/u.test(str) && /^\p{Ll}/u.test(next)) text += '­';
    else if (!/\s$/.test(str) && !/^\s/.test(next)) text += ' ';
  });
  return { text, offsets };
}

// Диапазоны страницы → части по элементам: [{item, from, to}] (позиции внутри строки элемента).
export function splitByItems(ranges, items, offsets) {
  const out = [];
  for (const [a, b] of ranges) {
    for (let i = 0; i < items.length; i += 1) {
      const s = offsets[i];
      const e = s + items[i].length;
      if (e <= a) continue;
      if (s >= b) break;
      const from = Math.max(a, s) - s;
      const to = Math.min(b, e) - s;
      if (to > from) out.push({ item: i, from, to });
    }
  }
  return out;
}

// Разбить строку на сегменты [{text, hit}] по диапазонам (для запасного просмотра Markdown).
export function segments(text, ranges) {
  const out = [];
  let pos = 0;
  for (const [a, b] of mergeRanges(ranges)) {
    if (a > pos) out.push({ text: text.slice(pos, a), hit: false });
    out.push({ text: text.slice(a, b), hit: true });
    pos = b;
  }
  if (pos < text.length) out.push({ text: text.slice(pos), hit: false });
  return out;
}

// --- слова вопроса ------------------------------------------------------------------------------------------------
// Служебные слова вопроса (список берётся из словаря интерфейса `viewer.stopwords`) в подсветку не попадают.

function stem(w) {                                  // грубая основа: хватает, чтобы «напряжение» находило «напряжением»
  if (w.length >= 7) return w.slice(0, -2);
  return w.length >= 5 ? w.slice(0, -1) : w;
}

// Основы значимых слов вопроса (нормализованные), для подсветки в просмотрщике.
export function questionTerms(question, stopWords = []) {
  const stop = new Set(stopWords);
  const words = normalizeMap(question).norm.split(' ').map((w) => w.replace(/[^\p{L}\p{N}_]/gu, '')).filter((w) => w.length >= 4 && !stop.has(w));
  return [...new Set(words.map(stem))].slice(0, 12);
}

// Диапазоны слов текста, начинающихся с одной из основ `terms`.
export function termRanges(text, terms) {
  const hay = normalizeMap(text);
  const out = [];
  for (const term of terms) {
    let from = 0;
    for (;;) {
      const k = hay.norm.indexOf(term, from);
      if (k < 0) break;
      from = k + term.length;
      if (k > 0 && /[\p{L}\p{N}]/u.test(hay.norm[k - 1])) continue;       // только с начала слова
      let e = k + term.length;
      while (e < hay.norm.length && /[\p{L}\p{N}_]/u.test(hay.norm[e])) e += 1;
      out.push([hay.map[k], hay.map[e - 1] + 1]);
      from = e;
    }
  }
  return mergeRanges(out);
}

// Диапазоны `ranges`, не пересекающиеся с `taken` (слова вопроса не перекрывают подсветку цитат).
export function subtractRanges(ranges, taken) {
  return ranges.filter(([a, b]) => !taken.some(([x, y]) => a < y && x < b));
}

export function segmentsOfItem(str, parts) {
  return segments(str, parts.map((p) => [p.from, p.to]));
}
