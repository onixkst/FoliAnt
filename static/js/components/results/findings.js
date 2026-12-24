// Находки в виде ленты: карточка с цитатами, отметка «цитата верна», раскрытие длинного текста.
import { html, useState } from '../../lib.js';
import { t } from '../../i18n.js';
import { sourceOf } from '../../search-api.js';
import { CiteBadges, SourceBadges, MARK } from './badges.js';

const LONG_TEXT = 700;

// Подсветка в источнике: слова вопроса или, если их нет, подтверждённые цитаты.
const highlightsOf = (f) => (f.terms && f.terms.length ? f.terms : f.quotes.filter((q) => q.status !== 'bad').map((q) => q.text));

// Параметры открытия просмотрщика источника для находки.
export function openArgs(res, f) {
  const src = res.docs.find((d) => d.md_path === f.md_path) || sourceOf(res, f.doc);
  return { md: f.md_path, name: f.doc, page: f.page_lo || undefined, pageHi: f.page_hi || undefined, highlights: highlightsOf(f), src };
}

function QuoteList({ f, onMark }) {
  if (!f.quotes || !f.quotes.length) return null;
  return html`<ul class="quotes">${f.quotes.map((q) => html`<li class=${`quote ${q.status}`}><span class="qmark" title=${t(`res.cite.${q.status}`)}>${MARK[q.status]}</span> <span>${q.text}</span></li>`)}</ul>
    ${f.q_bad && onMark ? html`<div class="quote-ok-row">${f.user_ok ? html`<span class="muted small-text">${t('res.quote_ok_marked')}</span>` : null}
      <button type="button" class="btn small linklike" title=${t('res.quote_ok_hint')} onClick=${() => onMark(f, !f.user_ok)}>${f.user_ok ? t('res.quote_ok_undo') : t('res.quote_ok')}</button></div>` : null}`;
}

function FindingCard({ f, res, linked, open, onMark }) {
  const [full, setFull] = useState(false);
  const long = f.text.length > LONG_TEXT;
  const label = `[${f.doc}${f.where ? `, ${f.where}` : ''}]`;
  const ref = linked
    ? html`<button type="button" class="ref-link" title=${t('res.open_source')} onClick=${() => open(openArgs(res, f))}>${label}</button>`
    : html`<b class="ref">${label}</b>`;
  return html`<article class=${`finding${f.q_bad ? ' unverified' : ''}`}>
    <header class="finding-head">${ref}
      <${CiteBadges} f=${f} /><${SourceBadges} f=${f} /><span class="spacer"></span><span class="muted small-text">${f.model || ''}</span>
    </header>
    <div class=${`finding-text${long && !full ? ' clamp' : ''}`}>${f.text}</div>
    ${long ? html`<button type="button" class="btn small linklike" onClick=${() => setFull(!full)}>${full ? t('res.collapse') : t('res.expand')}</button>` : null}
    <${QuoteList} f=${f} onMark=${onMark} />
  </article>`;
}

export function Feed({ list, res, linked, open, onMark }) {
  if (!list.length) return html`<p class="muted pad">${t('res.empty_filtered')}</p>`;
  return html`<div class="feed">${list.map((f) => html`<${FindingCard} f=${f} res=${res} linked=${linked} open=${open} onMark=${onMark} key=${f.id} />`)}</div>`;
}
