import { html, useState, useEffect } from '../lib.js';
import { useStore } from '../store.js';
import { t } from '../i18n.js';
import { post } from '../api.js';
import { PageHeader } from '../components/common.js';
import { TaskCard } from '../components/taskcard.js';
import { WarningList } from '../components/warnings.js';
import { InstallCard } from '../components/docling/install.js';
import { SourceCard } from '../components/docling/source.js';
import { OptionsCard } from '../components/docling/options.js';
import { DocsCard } from '../components/docling/docs.js';
import { loadOptions, loadDocs, startConvert } from '../docling-api.js';

const ACTIVE = ['queued', 'running', 'paused', 'cancelling'];

export function DoclingPage() {
  const tasks = useStore((s) => s.tasks);
  const values = useStore((s) => s.docling?.spec?.values);
  const [source, setSource] = useState(null);
  const [files, setFiles] = useState([]);
  const [warnings, setWarnings] = useState([]);
  useStore((s) => s.rev);

  useEffect(() => { loadOptions().catch(() => {}); }, []);
  const selected = files.filter((f) => f.selected);
  // предупреждения пересчитываются при смене файлов и настроек
  useEffect(() => {
    if (!values) return undefined;
    const id = setTimeout(() => post('/docling/warnings', { files }).then((r) => setWarnings(r.warnings)).catch(() => {}), 500);
    return () => clearTimeout(id);
  }, [JSON.stringify(values), files.length, files.filter((f) => f.selected).length]);
  // после завершения задачи Docling обновляем список документов
  const finished = Object.values(tasks).filter((x) => x.kind.startsWith('docling.') && !ACTIVE.includes(x.state)).length;
  useEffect(() => { loadDocs().catch(() => {}); }, [finished]);

  const start = () => startConvert(selected.map((f) => ({ path: f.path, root: f.root, pages: f.pages })), values);
  const mine = Object.values(tasks).filter((x) => x.kind.startsWith('docling.')).sort((a, b) => b.created - a.created);
  const shown = [...mine.filter((x) => ACTIVE.includes(x.state)), ...mine.filter((x) => !ACTIVE.includes(x.state)).slice(0, 1)];
  const blocked = warnings.some((w) => w.level === 'error');

  return html`<${PageHeader} title=${t('nav.docling')} />
    <${InstallCard} />
    <${SourceCard} source=${source} onSource=${setSource} files=${files} onFiles=${setFiles} />
    <${OptionsCard} values=${values} firstFile=${selected[0]} />
    <section class="card run-bar"><h2>${t('docling.run')}</h2>
      <${WarningList} warnings=${warnings} withFixes=${true} />
      <div class="row first"><button type="button" class="btn primary" disabled=${!selected.length || blocked} onClick=${start}>${t('docling.start')}</button>
        ${blocked ? html`<span class="muted">${t('docling.blocked')}</span>` : null}</div></section>
    ${shown.map((x) => html`<${TaskCard} key=${x.id} id=${x.id} />`)}
    <${DocsCard} />`;
}
