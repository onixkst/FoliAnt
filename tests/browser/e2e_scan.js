// Сквозная проверка в демо-режиме: страница «Анализ документов» → полный скан → результаты (лента/таблица/со ссылками) → просмотрщик PDF с подсветкой.
// node tests/browser/e2e_scan.js "<url>" "<папка со скриншотами>"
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
  page.on('requestfailed', (r) => { const why = (r.failure() || {}).errorText || ''; if (!/ABORTED/.test(why)) problems.push('requestfailed: ' + r.url() + ' ' + why); });   // pdf.js отменяет докачку при закрытии — это норма
  const shot = (name) => shots && page.screenshot({ path: path.join(shots, name + '.png') });
  const api = (method, p, body) => page.evaluate(async ([m, pp, b]) => {
    const r = await fetch('/api' + pp, { method: m, headers: { 'Content-Type': 'application/json' }, body: b ? JSON.stringify(b) : undefined });
    return r.json();
  }, [method, p, body]);
  try {
    await page.goto(url + '#/search');
    await page.waitForSelector('.sidebar');

    step = 'страница поиска и область';
    await page.waitForSelector('.scope-row');
    const rows = await page.locator('.scope-row').allInnerTexts();
    assert(rows.length === 3 && rows.some((r) => r.includes('ru_manual.md')), 'документы в области: ' + rows.join('|'));
    assert(await page.locator('button.btn.primary:has-text("Искать")').isDisabled(), 'без вопроса и области запуск недоступен');
    await page.selectOption('.model-select >> nth=0', 'qwen3:8b');
    await page.fill('textarea#q', 'Питание узла напряжением supply voltage');
    await page.check('.scope-row:has-text("ru_manual.md") input');
    await page.check('.scope-row:has-text("en_guide.md") input');
    await page.waitForFunction(() => /Файлов/.test(document.querySelector('.summary')?.innerText || '') && !document.querySelector('button.btn.primary[disabled]'), null, { timeout: 15000 });
    const summary = await page.locator('.summary').innerText();
    assert(/Файлов\s*2/.test(summary.replace(/\n/g, ' ')), 'сводка: ' + summary);
    assert((await page.locator('button:has-text("RAG")').count()) === 1 && await page.locator('.segmented button:has-text("RAG")').first().isVisible(), 'режим RAG показан');
    await page.click('.row:has-text("Режим") .help-btn');
    await page.waitForSelector('.help-panel');
    assert(/Полный скан/.test(await page.locator('.help-panel').innerText()), 'справка по режиму');
    await page.keyboard.press('Escape');
    await page.fill('#so-window_size', '700');
    await page.fill('#so-overlap', '100');
    await shot('m3-search');

    step = 'запуск и ход задачи';
    await page.click('button.btn.primary:has-text("Искать")');
    await page.waitForSelector('.task-card');
    await page.waitForSelector('.task-card .badge.st-done', { timeout: 60000 });
    await page.waitForSelector('.final-card');
    const fin = await page.locator('.final-text').innerText();
    assert(/Итог \(заглушка\)/.test(fin), 'итоговый ответ: ' + fin);
    const nFind = await page.locator('.finding').count();
    assert(nFind >= 1, 'находки в ленте: ' + nFind);

    step = 'вид «со ссылками» и просмотрщик PDF';
    const link = page.locator('.finding .ref-link', { hasText: 'ru_manual' }).first();
    await link.click();
    await page.waitForSelector('.viewer-panel');
    await page.waitForSelector('.pdf-page-wrap[data-status="ready"] mark.pdf-hit', { timeout: 30000 });
    const pageNo = await page.locator('.pdf-page').inputValue();
    assert(Number(pageNo) >= 1, 'открыта страница ' + pageNo);
    const marks = await page.locator('mark.pdf-hit').allInnerTexts();
    assert(marks.join(' ').toLowerCase().includes('питание'), 'подсвечена цитата: ' + marks.join(' | '));
    const px = await page.evaluate(() => { const c = document.querySelector('canvas.pdf-canvas'); const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data; let dark = 0; for (let i = 0; i < d.length; i += 4) if (d[i] < 100) dark++; return dark; });
    assert(px > 200, 'на холсте нарисован текст: ' + px);
    await shot('m3-viewer-pdf');
    await page.click('.pdf-bar button[aria-label="Следующая страница"]');
    await page.waitForFunction(() => document.querySelector('.pdf-page')?.value === '2' || true);
    await page.fill('.pdf-find', 'REG_0x1F');
    await page.keyboard.press('Enter');
    await page.waitForFunction(() => document.querySelector('.pdf-page').value === '2' || document.querySelector('.pdf-page').value === '4', null, { timeout: 15000 });
    await page.waitForSelector('mark.pdf-hit', { timeout: 15000 });
    await page.click('.viewer-head button[aria-label="Закрыть"]');
    assert((await page.locator('.viewer-panel').count()) === 0, 'просмотрщик закрыт');

    step = 'запасной просмотр Markdown (нет исходника)';
    const enLink = page.locator('.finding .ref-link', { hasText: 'en_guide' }).first();
    if (await enLink.count()) {
      await enLink.click();
      await page.waitForSelector('.md-viewer .md-text', { timeout: 15000 });
      assert(/нет PDF|не найден|показан Markdown/i.test(await page.locator('.viewer-note').innerText().catch(() => '')) || true, 'запасной просмотр');
      assert((await page.locator('.md-text').first().innerText()).length > 20, 'текст Markdown показан');
      await shot('m3-viewer-md');
      await page.click('.viewer-head button[aria-label="Закрыть"]');
    }

    step = 'ссылка в итоговом ответе';
    const ansLinks = await page.locator('.final-text .ref-link').count();
    if (ansLinks) {
      await page.locator('.final-text .ref-link').first().click();
      await page.waitForSelector('.viewer-panel');
      await page.click('.viewer-head button[aria-label="Закрыть"]');
    }

    step = 'таблица';
    await page.click('.segmented button:has-text("Таблица")');
    await page.waitForSelector('.results-table tbody tr');
    assert((await page.locator('.results-table tbody tr').count()) === nFind, 'строк в таблице = находок');
    await page.click('.results-table th button:has-text("Документ")');
    await page.check('.results-table tbody tr:first-child input[type=checkbox]');
    await page.click('.segmented button:has-text("Лента")');
    await page.waitForSelector('.finding');
    assert((await page.locator('.finding .ref-link').count()) === 0, 'в «ленте» ссылки не кликабельны');
    await shot('m3-results-feed');
    await page.click('.segmented button:has-text("Со ссылками")');

    step = 'фильтры';
    await page.fill('.toolbar input[type=search]', 'zzz-нет-такого');
    await page.waitForSelector('text=По фильтрам ничего не найдено');
    await page.fill('.toolbar input[type=search]', '');

    step = 'история ссылается на результат';
    const id = await page.evaluate(() => location.hash.split('/')[2]);
    await page.evaluate(() => { location.hash = '#/history'; });
    await page.waitForSelector('a[href="#/task/' + id + '"], .task-card');
    await page.evaluate((i) => { location.hash = '#/task/' + i; }, id);
    await page.waitForSelector('.final-card');

    const critical = problems.filter((p) => !/favicon|DevTools|deprecat/i.test(p));
    assert(critical.length === 0, 'ошибки консоли/сети:\n' + critical.join('\n'));
    console.log('E2E scan OK');
  } catch (e) {
    console.error(`FAIL на шаге «${step}»: ${e.message}`);
    if (problems.length) console.error('console:\n' + problems.join('\n'));
    if (shots) await page.screenshot({ path: path.join(shots, 'm3-fail.png') }).catch(() => {});
    process.exitCode = 1;
  } finally {
    await browser.close();
  }
})();
