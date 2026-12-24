// Состояние обозревателя файлов: корни (места, диски, недавние), листинг текущей папки, строка пути, фильтры и выбор.
import { useEffect, useRef, useState } from '../../lib.js';
import { get } from '../../api.js';

export function usePickerListing(opts) {
  const { mode, exts } = opts;
  const [roots, setRoots] = useState(null);
  const [path, setPath] = useState(null);
  const [listing, setListing] = useState(null);
  const [error, setError] = useState(null);
  const [selected, setSelected] = useState([]);
  const [input, setInput] = useState('');
  const [hidden, setHidden] = useState(false);
  const [allFiles, setAllFiles] = useState(false);
  const typed = useRef(false);   // пользователь уже вводит путь: стартовая папка не должна затереть ввод
  const seq = useRef(0);         // номер последнего запроса листинга: запоздавший ответ не должен затирать более новый переход

  const load = async (p, auto = false) => {
    if (!auto) typed.current = false;
    const my = ++seq.current;
    setError(null);
    try {
      const q = new URLSearchParams({ path: p, show_hidden: hidden, dirs_only: mode === 'folder' });
      if (exts.length && !allFiles) q.set('exts', exts.join(','));
      const r = await get(`/fs/list?${q}`);
      if (my !== seq.current) return;
      setListing(r); setPath(r.path); setSelected([]);
      if (!(auto && typed.current)) setInput(r.path);          // стартовый листинг не затирает путь, который пользователь уже начал вводить
    } catch (e) {
      if (my === seq.current) setError(e.code || 'error');
    }
  };

  useEffect(() => {
    get('/fs/roots').then((r) => {
      setRoots(r);
      const start = opts.start || (r.recent.find((x) => x.kind === 'folder')?.path) || r.places[0]?.path || r.drives[0]?.path;
      if (start && seq.current === 0 && !typed.current) load(start, true);       // пользователь успел перейти сам — стартовую папку не открываем
    });
  }, []);
  useEffect(() => { if (path) load(path); }, [hidden, allFiles]);

  const typePath = (value) => { typed.current = true; setInput(value); };
  return { roots, setRoots, path, listing, error, setError, selected, setSelected, input, typePath, hidden, setHidden, allFiles, setAllFiles, load };
}
