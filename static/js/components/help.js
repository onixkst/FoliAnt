import { html, useEffect } from '../lib.js';
import { useStore, setState } from '../store.js';
import { t, helpEntry } from '../i18n.js';
import { Icon } from '../icons.js';

const SECTIONS = ['what', 'more', 'less', 'recommend', 'when'];

export function HelpPanel() {
  const id = useStore((s) => s.help);
  useStore((s) => s.rev);
  useEffect(() => {
    if (!id) return undefined;
    const onKey = (e) => { if (e.key === 'Escape') setState({ help: null }); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [id]);
  if (!id) return null;
  const entry = helpEntry(id);
  return html`<aside class="help-panel" role="complementary" aria-label=${t('help.title')}>
    <div class="help-head"><h2>${entry ? entry.title : id}</h2>
      <button type="button" class="icon-btn" autofocus aria-label=${t('common.close')}
              onClick=${() => setState({ help: null })}><${Icon} name="x" /></button></div>
    ${entry ? SECTIONS.filter((k) => entry[k]).map((k) => html`
      <section><h3>${t(`help.section.${k}`)}</h3><p>${entry[k]}</p></section>`)
      : html`<p class="muted">${t('help.missing')}</p>`}
  </aside>`;
}
