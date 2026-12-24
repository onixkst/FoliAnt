import { t, getLang } from './i18n.js';

// 3725 → «1 ч 02 м», 125 → «2 м 05 с», 7 → «7 с»; null → «—»
export function formatDuration(sec) {
  if (sec === null || sec === undefined || !Number.isFinite(sec)) return '—';
  const s = Math.max(0, Math.round(sec));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const r = s % 60;
  if (h) return `${h} ${t('time.h')} ${String(m).padStart(2, '0')} ${t('time.m')}`;
  if (m) return `${m} ${t('time.m')} ${String(r).padStart(2, '0')} ${t('time.s')}`;
  return `${r} ${t('time.s')}`;
}

export function formatBytes(n) {
  if (n === null || n === undefined) return '';
  const units = ['b', 'kb', 'mb', 'gb', 'tb'];
  let v = n; let i = 0;
  while (v >= 1024 && i < units.length - 1) { v /= 1024; i++; }
  return `${i ? v.toFixed(v < 10 ? 1 : 0) : v} ${t(`size.${units[i]}`)}`;
}

export function formatDateTime(ts) {
  if (!ts) return '—';
  return new Intl.DateTimeFormat(getLang(), { dateStyle: 'short', timeStyle: 'medium' }).format(new Date(ts * 1000));
}

export function percent(progress) {
  if (!progress || !progress.total) return null;
  return Math.max(0, Math.min(100, (progress.done / progress.total) * 100));
}
