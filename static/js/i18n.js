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

// В любом тексте доступны {app} и {version}: название и версия программы с сервера (app/__init__.py).
const brand = () => ({ app: state.sys.name, version: state.sys.version });

function interpolate(text, params) {
  const all = { ...brand(), ...params };
  return text.replace(/\{(\w+)\}/g, (m, k) => (k in all && all[k] !== undefined ? String(all[k]) : m));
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

// Справка: в текстах подставляются только {app} и {version}, остальные фигурные скобки остаются как есть.
export function helpEntry(id) {
  const entry = dict.help[id];
  if (!entry) return entry;
  return Object.fromEntries(Object.entries(entry).map(([k, v]) => [k, typeof v === 'string' ? interpolate(v) : v]));
}
