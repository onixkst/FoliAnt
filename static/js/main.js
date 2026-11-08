import { html, render, useEffect } from './lib.js';
import { state, setState, useStore } from './store.js';
import { loadLang, t } from './i18n.js';
import { get, connectEvents } from './api.js';
import { handleEvent } from './events.js';
import { Sidebar } from './components/sidebar.js';
import { Toasts } from './components/toasts.js';
import { HelpPanel } from './components/help.js';
import { PickerHost } from './components/filepicker.js';
import { SearchPage } from './pages/search.js';
import { DoclingPage } from './pages/docling.js';
import { ModelsPage } from './pages/models.js';
import { HistoryPage } from './pages/history.js';
import { SettingsPage } from './pages/settings.js';
import { LabPage } from './pages/lab.js';
import { MemoryPage } from './pages/memory.js';
import { DEFAULT_PAGE } from './nav.js';
import { TaskPage } from './pages/taskpage.js';
import { ProfileSuggestion } from './components/profiles/suggestion.js';
import { ExitDialog, ExitScreen, installExitRequestListener } from './components/exitdialog.js';
import { Palette } from './components/palette.js';
import { TaskbarProgress } from './components/taskbar.js';
import { installHotkeys } from './hotkeys.js';

// Страницы по идентификаторам разделов (порядок и значки в меню — в nav.js).
const PAGES = { docling: DoclingPage, search: SearchPage, history: HistoryPage, memory: MemoryPage, models: ModelsPage,
  settings: SettingsPage, lab: LabPage };

function parseRoute() {
  const [, page = DEFAULT_PAGE, arg = null] = location.hash.split('/');
  setState({ route: { page, arg } });
}

// Тема/анимации/шрифт → атрибуты <html>; «системная» тема разрешается в light/dark здесь.
const media = window.matchMedia('(prefers-color-scheme: dark)');
export function applyUi() {
  const s = state.settings;
  const theme = s['ui.theme'] === 'system' ? (media.matches ? 'dark' : 'light') : s['ui.theme'];
  const root = document.documentElement;
  root.dataset.theme = theme || 'light';
  root.dataset.anim = s['ui.animations'] === false ? 'off' : 'on';
  root.dataset.fs = s['ui.font_size'] || 'm';
}

function App() {
  const route = useStore((s) => s.route);
  const connected = useStore((s) => s.connected) || Boolean(state.exited);
  const sys = useStore((s) => s.settings['ui.theme']);
  useStore((s) => s.settings['ui.animations']);
  useStore((s) => s.settings['ui.font_size']);
  useStore((s) => s.rev);
  useEffect(applyUi, [sys, state.settings['ui.animations'], state.settings['ui.font_size']]);
  useEffect(() => { document.title = `${state.sys.name}${state.sys.demo ? ' · ' + t('demo.badge') : ''}`; }, [state.rev]);
  const Page = route.page === 'task' ? null : (PAGES[route.page] || PAGES[DEFAULT_PAGE]);
  return html`<div class="app">
    <${Sidebar} />
    <main class="content" id="main">
      ${connected ? null : html`<div class="banner err" role="alert">${t('conn.lost')}</div>`}
      <${ProfileSuggestion} />
      ${route.page === 'task' ? html`<${TaskPage} id=${route.arg} />` : html`<${Page} />`}
    </main>
    <${HelpPanel} /><${PickerHost} /><${ExitDialog} /><${Palette} /><${TaskbarProgress} /><${Toasts} /><${ExitScreen} />
  </div>`;
}

async function boot() {
  const [sys, settings, schema] = await Promise.all([get('/system/info'), get('/settings'), get('/settings/schema')]);
  setState({ sys, settings: settings.values, schema: schema.definitions });
  await loadLang(settings.values['ui.language']);
  applyUi();
  media.addEventListener('change', applyUi);
  window.addEventListener('hashchange', parseRoute);
  installExitRequestListener();
  installHotkeys();
  parseRoute();
  connectEvents(handleEvent, (ok) => setState({ connected: ok }));
  // при закрытии окна сообщаем серверу (он сам решит, завершаться ли)
  window.addEventListener('pagehide', () => navigator.sendBeacon && navigator.sendBeacon('/api/ui/bye'));
  render(html`<${App} />`, document.getElementById('app'));
}

boot().catch((e) => {
  console.error(e);
  document.getElementById('app').textContent = `${document.title}: ${e.message}`;
});
