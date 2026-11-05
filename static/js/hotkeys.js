// Горячие клавиши: назначения хранятся в настройке `ui.hotkeys` ({действие: комбинация}), обработчик один на всё окно.
import { state } from './store.js';

export const ACTIONS = ['search.run', 'ui.close', 'nav.palette'];
const MODIFIER_KEYS = new Set(['Control', 'Shift', 'Alt', 'Meta', 'AltGraph']);
const closers = [];     // стек закрывателей: Esc закрывает самый верхний открытый слой (диалог, панель)

export function pushCloser(fn) {
  closers.push(fn);
  return () => { const i = closers.lastIndexOf(fn); if (i >= 0) closers.splice(i, 1); };
}

export function defaultHotkeys() {
  const def = state.schema.find((d) => d.key === 'ui.hotkeys');
  return def ? def.default : {};
}

export function bindings() {
  return { ...defaultHotkeys(), ...(state.settings['ui.hotkeys'] || {}) };
}

// Нормальная запись комбинации из события клавиатуры, например «Ctrl+Shift+K»; null — это просто модификатор.
export function comboFromEvent(e) {
  if (MODIFIER_KEYS.has(e.key)) return null;
  let key = e.key === ' ' ? 'Space' : e.key;
  if (key.length === 1) key = key.toUpperCase();
  if (e.code && /^Key[A-Z]$/.test(e.code)) key = e.code.slice(3);          // буква не зависит от раскладки
  if (e.code && /^Digit[0-9]$/.test(e.code)) key = e.code.slice(5);
  return [e.ctrlKey && 'Ctrl', e.altKey && 'Alt', e.shiftKey && 'Shift', e.metaKey && 'Meta', key].filter(Boolean).join('+');
}

// Без модификатора допустимы только Escape и F1–F12: иначе перестанет работать обычный ввод.
export function isAcceptable(combo) {
  return combo.includes('+') || /^(Escape|F([1-9]|1[0-2]))$/.test(combo);
}

export function runAction(action) {
  if (action === 'ui.close') {
    const top = closers[closers.length - 1];
    if (top) top();
  } else if (action === 'search.run') {
    if (state.route.page === 'search') window.dispatchEvent(new Event('foliant-search-run'));
  } else if (action === 'nav.palette') {
    window.dispatchEvent(new Event('foliant-palette'));
  }
}

export function installHotkeys() {
  window.addEventListener('keydown', (e) => {
    if (e.defaultPrevented || e.isComposing || state.hotkeyCapture) return;
    const combo = comboFromEvent(e);
    if (!combo) return;
    const action = Object.entries(bindings()).find(([, c]) => c && c === combo)?.[0];
    if (!action) return;
    if (action === 'ui.close' && !closers.length) return;
    e.preventDefault();
    runAction(action);
  });
}
