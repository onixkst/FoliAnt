// Итоговый ответ: текст со ссылками «[файл, стр. N]», открывающими источник, копирование и экспорт.
import { html, useMemo } from '../../lib.js';
import { t } from '../../i18n.js';
import { Icon } from '../../icons.js';
import { CopyButton } from '../common.js';
import { ExportBar } from '../exportbar.js';
import { REF_RE, sourceOf } from '../../search-api.js';

// Разбить текст на обычные куски и ссылки на страницы источников.
function splitRefs(text) {
  const parts = [];
  let last = 0;
  for (const m of text.matchAll(REF_RE)) {
    if (m.index > last) parts.push({ text: text.slice(last, m.index) });
    parts.push({ ref: m[0], name: m[1].trim(), page: Number(m[2]) });
    last = m.index + m[0].length;
  }
  if (last < text.length) parts.push({ text: text.slice(last) });
  return parts;
}

export function FinalAnswer({ id, res, linked, open }) {
  const text = res.final_text;
  const parts = useMemo(() => splitRefs(text), [text]);
  const final = res.final;
  const renderPart = (p) => {
    if (p.text !== undefined) return p.text;
    const src = linked ? sourceOf(res, p.name) : null;
    if (!src) return p.ref;
    return html`<button type="button" class="ref-link" title=${t('res.open_source')}
      onClick=${() => open({ md: src.md_path, name: src.name, page: p.page, highlights: [] })}>${p.ref}</button>`;
  };
  return html`<section class="card final-card" aria-label=${t('res.final')}>
    <div class="final-head"><h2>${t('res.final')}</h2>
      <span class="spacer"></span>
      <${CopyButton} text=${() => text} />
    </div>
    <${ExportBar} id=${id} />
    ${final && final.cites ? html`<p class="muted small-text">${t('res.cites_total', final.cites)}</p>` : null}
    ${final && final.two_stage ? html`<p class="muted small-text"><${Icon} name="info" size=${14} /> ${t('res.two_stage', { calls: final.calls })}</p>` : null}
    <div class="final-text">${parts.map(renderPart)}</div>
  </section>`;
}
