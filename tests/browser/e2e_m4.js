// Сквозная проверка M4 в демо-режиме: индекс → «Точные слова» → RAG → «Гибрид» (оценка отбора, расширение до полного скана).
// node tests/browser/e2e_m4.js "<url>" "<папка со скриншотами>"
const { chromium } = require('playwright');
const path = require('path');
const assert = (cond, msg) => { if (!cond) throw new Error(msg); };
let step = 'start';

(async () => {
  const [url, shots] = process.argv.slice(2);
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1500, height: 950 } });
  const problems = [];
  page.on('console', (m) => { if (['error', 'warning'].includes(m.type())) problems.push(m.type() + ': ' + m.text()); });
  page.on('pageerror', (e) => problems.push('pageerror: ' + e.message));
  const shot = (name) => shots && page.screenshot({ path: path.join(shots, name + '.png') });
  const api = (method, p, body) => page.evaluate(async ([m, pp, b]) => {
    const r = await fetch('/api' + pp, { method: m, headers: { 'Content-Type': 'application/json' }, body: b ? JSON.stringify(b) : undefined });
    return r.json();
  }, [method, p, body]);
  const setMode = async (label) => { await page.click(`.segmented button:has-text("${label}")`); await page.waitForTimeout(300); };
  const waitPlan = () => page.waitForFunction(() => /Файлов/.test(document.querySelector('.summary')?.innerText || ''), null, { timeout: 15000 });
  try {
    await page.goto(url + '#/search');
    await page.waitForSelector('.sidebar');
    await api('PUT', '/settings', { values: { 'models.embed': 'bge-m3:latest', 'models.llm': 'qwen3:8b', 'rag.options': { chunk_size: 300, chunk_overlap: 40 } } });
    await page.reload();
    await page.waitForSelector('.scope-row');
    await page.check('.scope-row:has-text("ru_manual.md") input');
    await page.check('.scope-row:has-text("en_guide.md") input');

    step = 'режим «Точные слова»: индекса нет → блокировка';
    await setMode('Точные слова');
    await page.waitForSelector('.index-line.stale', { timeout: 15000 });
    assert(/0 из 2/.test(await page.locator('.index-line').innerText()), 'индекс 0 из 2');
    await page.fill('textarea#q', 'REG_0x1F');
    await waitPlan();
    assert(await page.locator('button.btn.primary:has-text("Искать")').isDisabled(), 'без индекса поиск заблокирован');
    assert(/Индекс устарел/.test(await page.locator('.summary').innerText()), 'предупреждение INDEX_STALE в сводке');
    await shot('m4-words-noindex');

    step = 'построение индекса (только слова)';
    await page.click('button:has-text("Построить индекс")');
    await page.waitForSelector('.task-card .badge.st-done', { timeout: 60000 });
    assert(/документов проиндексировано/.test(await page.locator('.task-card').innerText()), 'счётчик документов');
    await page.evaluate(() => { location.hash = '#/search'; });
    await page.waitForSelector('.index-line:not(.stale)', { timeout: 15000 });
    assert(/2 из 2/.test(await page.locator('.index-line').innerText()), 'индекс 2 из 2');

    step = 'поиск по точным словам и просмотрщик';
    await page.waitForFunction(() => !document.querySelector('button.btn.primary[disabled]'), null, { timeout: 15000 });
    await page.click('button.btn.primary:has-text("Искать")');
    await page.waitForSelector('.task-card .badge.st-done', { timeout: 60000 });
    await page.waitForSelector('.finding');
    assert(!(await page.locator('.final-card').count()), 'у «слов» нет итогового ответа');
    assert((await page.locator('.cap.src-fts').count()) >= 1, 'источник «слова»');
    await page.locator('.finding .ref-link', { hasText: 'ru_manual' }).first().click();
    await page.waitForSelector('.pdf-page-wrap[data-status="ready"] mark.pdf-hit', { timeout: 30000 });
    const marks = (await page.locator('mark.pdf-hit').allInnerTexts()).join(' ');
    assert(/REG/i.test(marks) || /0x1F/i.test(marks), 'подсвечены найденные слова: ' + marks);
    await shot('m4-words-viewer');
    await page.click('.viewer-head button[aria-label="Закрыть"]');

    step = 'RAG: индекс с эмбеддингами и ответ';
    await page.evaluate(() => { location.hash = '#/search'; });
    await page.waitForSelector('.scope-row');
    await setMode('RAG');
    await page.waitForSelector('.index-line.stale', { timeout: 15000 });          // для RAG нужны эмбеддинги
    await page.fill('textarea#q', 'Питание узла напряжением');
    await page.click('button:has-text("Построить индекс")');
    await page.waitForSelector('.task-card .badge.st-done', { timeout: 60000 });
    await page.evaluate(() => { location.hash = '#/search'; });
    await page.waitForSelector('.index-line:not(.stale)', { timeout: 15000 });
    await page.waitForFunction(() => !document.querySelector('button.btn.primary[disabled]'), null, { timeout: 15000 });
    await page.fill('#ro-top_k', '4');
    await shot('m4-rag-search');
    await page.waitForTimeout(800);
    await page.click('button.btn.primary:has-text("Искать")');
    await page.waitForSelector('.task-card .badge.st-done', { timeout: 60000 });
    await page.waitForSelector('.final-card');
    assert(/Ответ \(заглушка\)/.test(await page.locator('.final-text').innerText()), 'ответ RAG');
    assert((await page.locator('.finding').count()) === 4, 'фрагментов: 4');
    assert(/близость/.test(await page.locator('.finding').first().innerText()), 'показана близость');
    await shot('m4-rag-result');

    step = 'Гибрид: оценка отбора, запуск, расширение до полного скана';
    await page.evaluate(() => { location.hash = '#/search'; });
    await page.waitForSelector('.scope-row');
    await setMode('Гибрид');
    await page.fill('textarea#q', 'Питание узла напряжением');
    await page.fill('#so-window_size', '700');
    await page.fill('#so-overlap', '100');
    await page.fill('#ro-hybrid_top_k', '3');
    await page.waitForFunction(() => !document.querySelector('.hybrid-preview button[disabled]') && !document.querySelector('button.btn.primary[disabled]'), null, { timeout: 15000 });
    await page.click('button:has-text("Оценить отбор")');
    await page.waitForSelector('.preview-result', { timeout: 15000 });
    assert(/Отобрано окон: \d+ из/.test(await page.locator('.preview-result').innerText()), 'оценка отбора');
    await shot('m4-hybrid-search');
    await page.click('button.btn.primary:has-text("Искать")');
    await page.waitForSelector('.task-card .badge.st-done', { timeout: 60000 });
    await page.waitForSelector('.hybrid-note');
    assert(/Гибрид прочитал/.test(await page.locator('.hybrid-note').innerText()), 'сводка гибрида в результате');
    await shot('m4-hybrid-result');
    const before = await page.evaluate(() => location.hash);
    await page.click('button:has-text("Расширить до полного скана")');
    await page.waitForFunction((b) => location.hash !== b, before);
    await page.waitForSelector('.task-card .badge.st-done', { timeout: 60000 });
    const t = await page.locator('.task-card .progress-text').innerText();
    assert(/окон/.test(t), 'полный скан после расширения: ' + t);

    const critical = problems.filter((p) => !/favicon|DevTools|deprecat/i.test(p));
    assert(critical.length === 0, 'ошибки консоли/сети:\n' + critical.join('\n'));
    console.log('E2E M4 OK');
  } catch (e) {
    console.error(`FAIL на шаге «${step}»: ${e.message}`);
    if (problems.length) console.error('console:\n' + problems.join('\n'));
    if (shots) await page.screenshot({ path: path.join(shots, 'm4-fail.png') }).catch(() => {});
    process.exitCode = 1;
  } finally {
    await browser.close();
  }
})();
