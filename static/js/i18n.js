// Словари интерфейса. Ключи — плоские; множественные формы: key.one / key.few / key.many / key.other.
import { state, setState } from './store.js';

let dict = { ui: {}, help: {} };
let lang = 'ru';

export const getLang = () => lang;

export async function loadLang(next) {
  const r = await fetch(`/api/i18n/${next}`);
  if (!r.ok) throw new Error(`i18n ${next}: ${r.status}`);
  dict = await r.json();
  lang = next;
  document.documentElement.lang = next;
  setState({ rev: state.rev + 1 });
}

function interpolate(text, params) {
  if (!params) return text;
  return text.replace(/\{(\w+)\}/g, (m, k) => (k in params ? String(params[k]) : m));
}

export function has(key) { return key in dict.ui; }

export function t(key, params) {
  const text = dict.ui[key];
  return text === undefined ? `⟦${key}⟧` : interpolate(text, params);
}

// Множественное число по правилам языка: tn('unit.files', 5) → «5 файлов»
export function tn(key, n, params) {
  const cat = new Intl.PluralRules(lang).select(n);
  const text = dict.ui[`${key}.${cat}`] ?? dict.ui[`${key}.other`];
  return text === undefined ? `⟦${key}.${cat}⟧` : interpolate(text, { n, ...params });
}

export function helpEntry(id) { return dict.help[id]; }
