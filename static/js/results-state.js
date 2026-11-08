// Состояние страницы результатов скана: загрузка результата, фильтры, статистика цитат, проверка гибрида, просмотрщик источника.
import { useEffect, useMemo, useState } from './lib.js';
import { useStore, reportError } from './store.js';
import { t } from './i18n.js';
import { get, post } from './api.js';
import { loadScanResult, markQuoteOk } from './search-api.js';
import { questionTerms } from './viewer/textmatch.js';

export const ACTIVE_STATES = ['queued', 'running', 'paused', 'cancelling'];

const verified = (f) => !f.q_bad || Boolean(f.user_ok);

// Результат задачи `id` и производные от него данные; `task` — представление задачи из хранилища.
export function useScanResults(id, task) {
  const res = useStore((s) => s.scan[id]);
  const [filter, setFilter] = useState({ q: '', doc: '', hideBad: false });
  const [qstats, setQstats] = useState([]);
  const [recall, setRecall] = useState(null);
  const [recallBusy, setRecallBusy] = useState(false);
  const finishedKey = task ? `${task.state}:${task.finished || ''}` : '';
  const marked = res ? res.findings.filter((f) => f.user_ok).length : 0;

  useEffect(() => { loadScanResult(id).catch(() => {}); }, [id, finishedKey]);
  useEffect(() => {
    get('/search/quote-stats').then((r) => setQstats(r.models.filter((m) => m.false_flags > 0))).catch(() => {});
  }, [id, marked]);

  const list = useMemo(() => {
    if (!res) return [];
    const q = filter.q.trim().toLowerCase();
    return res.findings.filter((f) => (!filter.doc || f.doc === filter.doc) && (!filter.hideBad || verified(f))
      && (!q || f.text.toLowerCase().includes(q) || f.doc.toLowerCase().includes(q)));
  }, [res, filter]);

  // сколько окон с находками пропустил бы гибрид
  const checkHybrid = async () => {
    setRecallBusy(true);
    try { setRecall(await post(`/search/${id}/hybrid-recall`, {})); } catch (e) { reportError(e); }
    setRecallBusy(false);
  };
  const mark = (f, ok) => markQuoteOk(id, f, ok).catch(reportError);
  const docs = res ? [...new Set(res.findings.map((f) => f.doc))] : [];
  return { res, list, docs, filter, setFilter, qstats, recall, recallBusy, checkHybrid, closeRecall: () => setRecall(null), mark };
}

// Панель просмотра источника справа от результатов: что открыто и как открыть.
export function useSourceViewer(id, task) {
  const [target, setTarget] = useState(null);
  useEffect(() => { setTarget(null); }, [id]);
  const open = (a) => setTarget({ md: a.md, name: a.name, page: a.page, pageHi: a.pageHi, highlights: a.highlights,
    terms: questionTerms(task.params?.question || '', t('viewer.stopwords').split(',')), key: Date.now() });
  return { target, open, close: () => setTarget(null) };
}
