// Скриншоты интерфейса и проверка консоли браузера (CSP, ошибки JS). Запуск:
//   node tools/screenshots.js "<url с токеном>" reports/screens
// Требует Node и Playwright (в облачной среде уже установлены).
const { chromium } = require('playwright');
const fs = require('fs');
const path = require('path');

(async () => {
  const [url, outDir = 'reports/screens'] = process.argv.slice(2);
  if (!url) { console.error('usage: node tools/screenshots.js <url> [outDir]'); process.exit(2); }
  fs.mkdirSync(outDir, { recursive: true });
  const browser = await chromium.launch();
  const problems = [];
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 800 }, deviceScaleFactor: 1 });
  const page = await ctx.newPage();
  page.on('console', (m) => { if (['error', 'warning'].includes(m.type())) problems.push(`console.${m.type()}: ${m.text()}`); });
  page.on('pageerror', (e) => problems.push(`pageerror: ${e.message}`));
  page.on('requestfailed', (r) => problems.push(`requestfailed: ${r.url()}`));
  const shot = async (name) => { await page.waitForTimeout(400); await page.screenshot({ path: path.join(outDir, `${name}.png`) }); };
  const base = new URL(url);
  await page.goto(url);
  await page.waitForSelector('.sidebar');
  const go = async (hash) => { await page.evaluate((h) => { location.hash = h; }, hash); await page.waitForTimeout(250); };

  // Лаборатория: запускаем задачу и снимаем три режима карточки
  await go('#/lab');
  await page.click('text=/Запустить$|Run$/');
  await page.waitForSelector('.task-card');
  await page.waitForTimeout(3500);
  for (const mode of ['minimal', 'animated', 'detailed']) {
    await page.evaluate(async (m) => { await fetch('/api/settings', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ values: { 'ui.task_detail': m } }) }); }, mode);
    await page.waitForTimeout(500);
    await shot(`lab-${mode}`);
  }
  await page.click('.task-controls >> text=/Пауза|Pause/');
  await page.waitForTimeout(1500);
  await shot('lab-paused');
  // Выбор файлов
  await page.click('text=/Файлы…|Files…/');
  await page.waitForSelector('.picker');
  await shot('picker');
  await page.keyboard.press('Escape');
  // Прочие разделы
  for (const p of ['search', 'history', 'settings']) { await go(`#/${p}`); await shot(p); }
  // Тёмная тема и английский
  await page.evaluate(async () => { await fetch('/api/settings', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ values: { 'ui.theme': 'dark', 'ui.language': 'en' } }) }); });
  await page.reload(); await page.waitForSelector('.sidebar');
  await go('#/lab'); await shot('lab-dark-en');
  await go('#/settings'); await shot('settings-dark-en');
  // вернуть настройки
  await page.evaluate(async () => { await fetch('/api/settings', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ values: { 'ui.theme': 'system', 'ui.language': 'ru', 'ui.task_detail': 'animated' } }) }); });
  await browser.close();
  const uniq = [...new Set(problems)];
  console.log(uniq.length ? `PROBLEMS (${uniq.length}):\n` + uniq.join('\n') : 'no console problems');
  process.exit(uniq.length ? 1 : 0);
})();
