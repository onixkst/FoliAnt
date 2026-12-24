// Текстовые подписи для строк истории: тип, режим, модель, результат и цель запуска.
import { t } from '../../i18n.js';

const lastSegment = (path) => String(path || '').split(/[\\/]/).filter(Boolean).pop() || '';

export const kindOf = (x) => (x.kind.startsWith('search.') ? 'search' : x.kind.startsWith('docling.') ? 'docling' : x.kind);

export function modeLabel(x) {
  if (x.kind === 'search.compare') return t('history.mode.compare');
  const mode = x.params && x.params.mode;
  return mode ? t(`search.mode.${mode}`) : '';
}

export function modelLabel(x) {
  const p = x.params || {};
  if (x.kind === 'search.compare') return `${p.llm} · ${p.llm_b}`;
  if (x.kind === 'index.build') return p.embed_model || '';
  if (x.kind === 'search.words') return '';
  return p.llm || '';
}

export function resultLabel(x) {
  const c = x.counters || {};
  if (x.kind.startsWith('docling.')) return c.files ? t('history.res.files', { n: c.files }) : '';
  if (x.kind === 'index.build') return c.docs ? t('history.res.docs', { n: c.docs }) : '';
  if (x.kind === 'search.compare') return c.found_A !== undefined ? `A ${c.found_A} · B ${c.found_B}` : '';
  return c.found !== undefined ? t('history.res.found', { n: c.found }) : '';
}

// Что обрабатывалось: для Docling — число файлов и первая папка/файл, для поиска — первая цель и «(+N)».
export function targetLabel(x) {
  const p = x.params || {};
  if (x.kind.startsWith('docling.')) {
    const items = p.items || [];
    return items.length ? `${items.length} · ${lastSegment(items[0].root || items[0].path)}` : '';
  }
  const targets = p.targets || [];
  if (!targets.length) return '';
  return lastSegment(targets[0]) + (targets.length > 1 ? ` (+${targets.length - 1})` : '');
}
