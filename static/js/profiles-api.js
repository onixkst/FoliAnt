// Общие действия профилей настроек.
import { setState } from './store.js';
import { get } from './api.js';

// После применения профиля значения настроек на сервере изменились — перечитываем их.
export async function refreshSettings() {
  const s = await get('/settings');
  setState({ settings: s.values });
}
