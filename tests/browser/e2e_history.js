// Сквозная проверка в демо-режиме: шаблоны → запуск → экспорт → история (повтор, очистка) → профили → диагностика.
// node tests/browser/e2e_history.js "<url>" "<папка со скриншотами>" "<папка для импорта профиля>"
const { chromium } = require('playwright');
const path = require('path');
const assert = (cond, msg) => { if (!cond) throw new Error(msg); };
let step = 'start';

(async () => {
  const [url, shots] = process.argv.slice(2);
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1500, height: 950 } });
  page.on('dialog', (d) => d.accept(d.type() === 'prompt' ? 'Переименованный профиль' : undefined));
  const problems = [];
  page.on('console', (m) => { if (['error', 'warning'].includes(m.type())) problems.push(m.type() + ': ' + m.text()); });
  page.on('pageerror', (e) => problems.push('pageerror: ' + e.message));
  const shot = (name) => shots && page.screenshot({ path: path.join(shots, name + '.png') });
  const api = (method, p, body) => page.evaluate(async ([m, pp, b]) => {
    const r = await fetch('/api' + pp, { method: m, headers: { 'Content-Type': 'application/json' }, body: b ? JSON.stringify(b) : undefined });
    return r.json();
  }, [method, p, body]);
  try {
    await page.goto(url + '#/search');
    await page.waitForSelector('.scope-row');
    await page.check('.scope-row:has-text("ru_manual.md") input');
    await page.selectOption('.model-select >> nth=0', 'qwen3:8b');

    step = 'шаблоны';
    await page.click('summary.tpl-summary');
    await page.waitForSelector('.tpl-row');
    assert((await page.locator('.tpl-row').count()) >= 6, 'встроенные шаблоны');
    await page.fill('textarea#q', 'Питание узла напряжением');
    await page.fill('input[placeholder="Название шаблона"]', 'Мой вопрос про питание');
    await page.click('button:has-text("Сохранить текущий вопрос")');
    await page.waitForSelector('.tpl-row:has-text("Мой вопрос про питание")');
    await page.fill('input[placeholder="Поиск по шаблонам"]', 'питание');
    await page.waitForFunction(() => document.querySelectorAll('.tpl-row').length === 1);
    await shot('m6-templates');
    await page.fill('textarea#q', '');
    await page.click('.tpl-row:has-text("Мой вопрос про питание") button:has-text("Запустить")');
    await page.waitForSelector('.task-card .badge.st-done', { timeout: 60000 });
    assert(/Питание узла напряжением/.test(await page.locator('.task-card h3').first().innerText()), 'шаблон подставил вопрос и запустил поиск');

    step = 'экспорт';
    await page.waitForSelector('.export-bar');
    await page.click('.export-bar button:has-text("Экспорт .xlsx")');
    await page.waitForSelector('.export-done');
    assert(/\.xlsx/.test(await page.locator('.export-done').innerText()), 'файл xlsx сохранён');
    await page.click('.export-bar button:has-text("Экспорт .md")');
    await page.waitForFunction(() => /\.md/.test(document.querySelector('.export-done')?.innerText || ''));
    const id = await page.evaluate(() => location.hash.split('/')[2]);
    await shot('m6-export');

    step = 'история: фильтры и повтор';
    await page.evaluate(() => { location.hash = '#/history'; });
    await page.waitForSelector('.history-table tbody tr');
    await page.selectOption('select[aria-label="Вид запуска"]', 'search');
    await page.waitForSelector('.history-table tbody tr');
    assert(/Полный скан/.test(await page.locator('.history-table tbody tr').first().innerText()), 'режим в строке истории');
    await shot('m6-history');
    await page.fill('textarea#q', '').catch(() => {});
    await page.click('.history-table tbody tr button:has-text("Повторить")');
    await page.waitForSelector('.reopened');
    assert((await page.inputValue('textarea#q')) === 'Питание узла напряжением', 'вопрос восстановлен');
    assert(/window_size|Размер окна/.test(await page.locator('body').innerText()), 'настройки показаны');

    step = 'история: очистка';
    await page.evaluate(() => { location.hash = '#/history'; });
    await page.waitForSelector('.history-table tbody tr');
    await page.check('.history-table tbody tr:first-child input[type=checkbox]');
    await page.click('button:has-text("Удалить выбранные")');
    await page.waitForFunction(() => document.querySelectorAll('.history-table tbody tr').length === 0 || /Нет запусков|пуст/i.test(document.body.innerText));
    const left = await api('GET', '/tasks');
    assert(!left.tasks.some((t) => t.id === id), 'запуск удалён из базы');

    step = 'профили и диагностика';
    await page.evaluate(() => { location.hash = '#/settings'; });
    await page.waitForSelector('input[placeholder="Название профиля"]');
    // готовые профили под VRAM + ОЗУ: девять строк, применение меняет настройки
    await page.waitForSelector('tr:has-text("24 ГБ VRAM + 64 ГБ ОЗУ")');
    assert((await page.locator('tr:has-text("ГБ VRAM + ")').count()) === 9, 'девять готовых профилей');
    await page.click('tr:has-text("12 ГБ VRAM + 32 ГБ ОЗУ") button:has-text("Применить")');
    await page.waitForFunction(async () => { const v = (await (await fetch('/api/settings')).json()).values; return v['model.params'].num_ctx === 16384 && v['scan.options'].window_size === 20000; });
    await page.selectOption('select.input >> nth=0', { index: 0 }).catch(() => {});
    await page.fill('input[placeholder="Название профиля"]', 'Мой ПК');
    await page.click('button:has-text("Сохранить текущие настройки")');
    await page.waitForSelector('td:has-text("Мой ПК")');
    await page.click('tr:has-text("Мой ПК") button:has-text("Дублировать")');
    await page.waitForSelector('td:has-text("Мой ПК (копия)")');
    await page.click('tr:has-text("Мой ПК (копия)") button:has-text("Переименовать")');
    await page.waitForSelector('td:has-text("Переименованный профиль")');
    await page.click('tr:has-text("Мой ПК") button:has-text("Экспорт .json") >> nth=0');
    await page.waitForSelector('.export-done');
    await page.click('button:has-text("Показать отчёт")');
    await page.waitForSelector('pre.mono-box');
    const rep = await page.locator('pre.mono-box').innerText();
    assert(/## Система/.test(rep) && /## Ollama/.test(rep) && !/Питание узла напряжением/.test(rep), 'отчёт без вопросов');
    await page.click('summary:has-text("Лицензии")');
    await page.waitForSelector('td:has-text("Apache-2.0")');
    await shot('m6-settings');

    const critical = problems.filter((p) => !/favicon|DevTools|deprecat/i.test(p));
    assert(critical.length === 0, 'ошибки консоли/сети:\n' + critical.join('\n'));
    console.log('E2E history OK');
  } catch (e) {
    console.error(`FAIL на шаге «${step}»: ${e.message}`);
    if (problems.length) console.error('console:\n' + problems.join('\n'));
    if (shots) await page.screenshot({ path: path.join(shots, 'm6-fail.png') }).catch(() => {});
    process.exitCode = 1;
  } finally {
    await browser.close();
  }
})();
