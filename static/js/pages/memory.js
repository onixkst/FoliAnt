import { html, useEffect } from '../lib.js';
import { useStore } from '../store.js';
import { t } from '../i18n.js';
import { PageHeader } from '../components/common.js';
import { GpuCard } from '../components/gpu.js';
import { RamCard, MemoryCard, useMemoryData } from '../components/memory.js';
import { loadGpu } from '../models-api.js';

const GPU_REFRESH_MS = 5000;

// «Память машины»: ОЗУ, видеокарта и то, что занимает память в программе.
export function MemoryPage() {
  const gpu = useStore((s) => s.gpu);
  const [data, refresh] = useMemoryData();
  useStore((s) => s.rev);
  useEffect(() => {
    loadGpu();
    const id = setInterval(() => loadGpu(), GPU_REFRESH_MS);
    return () => clearInterval(id);
  }, []);
  return html`<${PageHeader} title=${t('nav.memory')} />
    <${RamCard} data=${data} />
    <${GpuCard} gpu=${gpu} />
    <${MemoryCard} data=${data} refresh=${refresh} />`;
}
