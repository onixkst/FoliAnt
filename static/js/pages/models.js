// Раздел «Параметры моделей»: подключение к Ollama, активные модели, параметры запуска и оценка VRAM, списки моделей.
import { html } from '../lib.js';
import { useStore, toast } from '../store.js';
import { t } from '../i18n.js';
import { PageHeader } from '../components/common.js';
import { WarningList } from '../components/warnings.js';
import { saveSetting } from '../models-api.js';
import { useModelsPage } from '../models-state.js';
import { ConnectionCard } from '../components/models/connection.js';
import { ActiveModels } from '../components/models/active.js';
import { ModelParamsCard } from '../components/models/params-section.js';
import { ModelsTable, LoadedCard } from '../components/models/tables.js';
import { ServerEnvCard } from '../components/models/server-env.js';

// Выбор активной модели из таблицы: сохраняет настройку и сообщает об этом.
const makeActive = (settingKey) => (m) => { saveSetting(settingKey, m.name); toast('success', 'models.toast.active_set', { name: m.name }); };

export function ModelsPage() {
  const { data, settings, connected, vram, warnings } = useModelsPage();
  useStore((s) => s.rev);
  const models = data?.models || [];
  return html`<${PageHeader} title=${t('nav.models')} />
    <${ConnectionCard} status=${data?.ollama} />
    ${connected ? html`
      <${ActiveModels} models=${models} />
      <${ModelParamsCard} warnings=${warnings} vram=${vram} settings=${settings} />
      <${LoadedCard} ps=${data.ps || []} />
      <${ModelsTable} models=${models} kind="llm" active=${settings['models.llm']} onPick=${makeActive('models.llm')} />
      <${ModelsTable} models=${models} kind="embedding" active=${settings['models.embed']} onPick=${makeActive('models.embed')} />`
      : html`<section class="card"><p class="muted">${t('models.need_connection')}</p><${WarningList} warnings=${warnings} withFixes=${true} /></section>`}
    <${ServerEnvCard} status=${data?.ollama} />`;
}
