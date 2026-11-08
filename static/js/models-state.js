// Состояние страницы «Параметры моделей»: список моделей (с периодическим обновлением), оценка VRAM и предупреждения.
import { useEffect, useRef, useState } from './lib.js';
import { useStore } from './store.js';
import { post } from './api.js';
import { loadModels, loadSpec } from './models-api.js';

const REFRESH_MS = 6000;
const ESTIMATE_DELAY_MS = 600;

export function useModelsPage() {
  const data = useStore((s) => s.modelsData);
  const settings = useStore((s) => s.settings);
  const [vram, setVram] = useState(null);
  const [warnings, setWarnings] = useState([]);
  const seq = useRef(0);
  const connected = data?.ollama?.state === 'connected';

  useEffect(() => {
    const refresh = (full) => loadModels(full).catch(() => { /* статус покажет «не запущена» */ });
    loadSpec().catch(() => {});
    refresh(true);
    const id = setInterval(() => refresh(false), REFRESH_MS);
    return () => clearInterval(id);
  }, []);

  // оценка VRAM и предупреждения пересчитываются при смене модели и параметров
  const llm = settings['models.llm'];
  const inputs = [llm, JSON.stringify(settings['model.params']), settings['vram.parallel'], settings['vram.kv_cache_type'], settings['vram.overhead_gb'],
    connected, data?.models?.length];
  useEffect(() => {
    const checkWarnings = () => post('/warnings/check', { mode: 'scan' });
    if (!connected) {
      setVram(null);
      checkWarnings().then((r) => setWarnings(r.warnings)).catch(() => {});
      return undefined;
    }
    const my = ++seq.current;
    const timer = setTimeout(async () => {
      try {
        const [w, v] = await Promise.all([checkWarnings(), llm ? post('/vram/estimate', { model: llm }).catch(() => null) : Promise.resolve(null)]);
        if (my === seq.current) { setWarnings(w.warnings); setVram(v); }
      } catch { /* сервер недоступен */ }
    }, ESTIMATE_DELAY_MS);
    return () => clearTimeout(timer);
  }, inputs);

  return { data, settings, connected, vram, warnings };
}
