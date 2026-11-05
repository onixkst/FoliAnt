// Сквозная проверка в демо-режиме: «Сравнить модели или настройки» → прогон A и B → метрики, согласие, итоги рядом → «Использовать как итог».
// node tests/browser/e2e_compare.js "<url>" "<папка со скриншотами>"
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
  try {
    await page.goto(url + '#/search');
    await page.waitForSelector('.scope-row');
    await page.check('.scope-row:has-text("ru_manual.md") input');
    await page.check('.scope-row:has-text("en_guide.md") input');
    await page.selectOption('.model-select >> nth=0', 'qwen3:8b');
    await page.fill('textarea#q', 'Питание узла напряжением supply voltage');

    step = 'включение сравнения';
    await page.check('label:has-text("Сравнить модели или настройки") input');
    await page.waitForSelector('text=Модель B');
    assert(await page.locator('button.btn.primary:has-text("Сравнить")').isDisabled(), 'без модели B сравнение заблокировано');
    await page.selectOption('.model-select >> nth=1', 'gemma3:12b');
    await page.click('.segmented button:has-text("первые N")');
    await page.fill('#cmp-n', '4');
    await page.fill('#so-window_size', '600');
    await page.fill('#so-overlap', '50');
    await page.waitForFunction(() => /Выборка: 4 окон/.test(document.querySelector('.summary')?.innerText || '') && !document.querySelector('button.btn.primary[disabled]'), null, { timeout: 15000 });
    assert(/время уточнится/.test(await page.locator('.cmp-sum').innerText()), 'оценка времени пока неизвестна');
    await shot('m5-compare-setup');

    step = 'запуск и результат';
    await page.click('button.btn.primary:has-text("Сравнить")');
    await page.waitForSelector('.task-card .badge.st-done', { timeout: 90000 });
    await page.waitForSelector('.cmp-metrics');
    const metrics = await page.locator('.cmp-metrics').innerText();
    assert(/qwen3:8b/.test(metrics) && /gemma3:12b/.test(metrics) && /Токенов в секунду/.test(metrics), 'метрики: ' + metrics);
    assert((await page.locator('.cmp-final').count()) === 2, 'два итоговых ответа рядом');
    assert((await page.locator('.cmp-window').count()) === 4, 'четыре окна выборки');
    assert(/Расхождений: 0 %/.test(await page.locator('.cmp-agree').innerText()), 'заглушка отвечает одинаково');
    await shot('m5-compare-result');

    step = 'фильтры и просмотр источника';
    await page.click('.chip:has-text("только A")');
    await page.waitForSelector('text=По фильтрам ничего не найдено');
    await page.click('.chip:has-text("все")');
    await page.locator('.cmp-window .ref-link', { hasText: 'ru_manual' }).first().click();
    await page.waitForSelector('.viewer-panel');
    await page.click('.viewer-head button[aria-label="Закрыть"]');

    step = 'использовать ответ B как итог';
    await page.click('button:has-text("Использовать ответ B как итог")');
    await page.waitForSelector('.cmp-final.chosen');
    await page.waitForSelector('.final-card', { timeout: 15000 });
    assert(/выбран ответ модели B/.test(await page.locator('text=Итогом выбран ответ модели B').first().innerText()), 'сообщение о выборе');
    assert((await page.locator('.finding').count()) >= 1, 'находки выбранной модели показаны');
    await shot('m5-compare-used');

    step = 'экспорт';
    const id = await page.evaluate(() => location.hash.split('/')[2]);
    const ex = await page.evaluate(async (i) => (await fetch(`/api/search/${i}/compare/export`)).json(), id);
    assert(/Сравнение моделей/.test(ex.text) && /\| Метрика \| A \| B \|/.test(ex.text), 'экспорт markdown');

    const critical = problems.filter((p) => !/favicon|DevTools|deprecat/i.test(p));
    assert(critical.length === 0, 'ошибки консоли/сети:\n' + critical.join('\n'));
    console.log('E2E compare OK');
  } catch (e) {
    console.error(`FAIL на шаге «${step}»: ${e.message}`);
    if (problems.length) console.error('console:\n' + problems.join('\n'));
    if (shots) await page.screenshot({ path: path.join(shots, 'm5-fail.png') }).catch(() => {});
    process.exitCode = 1;
  } finally {
    await browser.close();
  }
})();
