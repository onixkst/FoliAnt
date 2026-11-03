// Сквозная проверка критерия M0 в headless-браузере: пауза/продолжение/отмена, ETA, язык и тема, режимы карточки,
// выбор файлов. Запуск: node tests/browser/e2e_m0.js "<url с токеном>" "<папка с tests/data/md>"
const { chromium } = require('playwright');

const fail = (msg) => { console.error('FAIL: ' + msg); process.exitCode = 1; };
const assert = (cond, msg) => { if (!cond) throw new Error(msg); };

(async () => {
  const [url, mdDir] = process.argv.slice(2);
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
  const problems = [];
  page.on('console', (m) => { if (['error', 'warning'].includes(m.type())) problems.push(m.text()); });
  page.on('pageerror', (e) => problems.push(e.message));
  try {
    await page.goto(url);
    await page.waitForSelector('.sidebar');
    assert(await page.getAttribute('html', 'lang') === 'ru', 'язык по умолчанию ru');
    assert((await page.locator('.demo-badge').innerText()).trim() === 'ДЕМО', 'виден значок ДЕМО');
    await page.evaluate(() => { location.hash = '#/lab'; });

    // --- фиктивная задача: старт, ETA, пауза, продолжение, отмена ---
    await page.fill('input[type=number] >> nth=0', '40');
    await page.fill('input[type=number] >> nth=1', '0.2');
    await page.click('button:has-text("Запустить")  >> nth=0');
    await page.waitForSelector('.task-card .badge.st-running');
    await page.waitForFunction(() => /\d+ %/.test(document.querySelector('.pct')?.textContent || '') && !/^0 %/.test(document.querySelector('.pct').textContent));
    await page.waitForFunction(() => /Осталось: .*[0-9]/.test(document.querySelector('.times')?.textContent || ''), null, { timeout: 15000 });
    const sidebarTask = await page.locator('.mini-task').innerText();
    assert(/%/.test(sidebarTask), 'индикатор активной задачи в левом меню показывает процент: ' + sidebarTask);

    await page.click('.task-controls button:has-text("Пауза")');
    await page.waitForSelector('.task-card .badge.st-paused', { timeout: 10000 });
    const t1 = await page.locator('.times').first().innerText();
    await page.waitForTimeout(2300);
    const t2 = await page.locator('.times').first().innerText();
    assert(t1 === t2, `таймеры заморожены на паузе: «${t1}» → «${t2}»`);
    await page.click('.task-controls button:has-text("Продолжить")');
    await page.waitForSelector('.task-card .badge.st-running');
    await page.waitForTimeout(1500);
    const t3 = await page.locator('.times').first().innerText();
    assert(t3 !== t2, 'после продолжения таймеры идут');
    await page.click('.task-controls button:has-text("Отмена")');
    await page.waitForSelector('.task-card .badge.st-canceled', { timeout: 10000 });
    assert(/Итоговое время/.test(await page.locator('.times').first().innerText()), 'после остановки показано итоговое время');

    // --- режимы карточки ---
    await page.click('button.seg:has-text("Минимальный") >> nth=0');
    await page.waitForFunction(() => !document.querySelector('.stages'));
    await page.click('button.seg:has-text("Подробный") >> nth=0');
    await page.waitForSelector('.log-box');
    await page.click('button.seg:has-text("С анимацией") >> nth=0');
    await page.waitForSelector('.stages');

    // --- выбор файлов ---
    await page.click('button:has-text("Файлы…")');
    await page.waitForSelector('.picker');
    await page.fill('.path-input', mdDir);
    await page.press('.path-input', 'Enter');
    await page.waitForSelector('.file-row:has-text("ru_manual.md")');
    await page.click('.file-row:has-text("ru_manual.md")');
    await page.click('.file-row:has-text("en_guide.md")');
    await page.click('.modal-foot button.primary');
    await page.waitForSelector('.picked li');
    const picked = await page.locator('.picked li').allInnerTexts();
    assert(picked.length === 2 && picked.some((p) => p.endsWith('ru_manual.md')), 'выбраны оба файла: ' + picked);
    // кириллица и пробелы в пути
    await page.click('button:has-text("Папка…")');
    await page.fill('.path-input', mdDir);
    await page.press('.path-input', 'Enter');
    await page.waitForSelector('.crumbs');
    await page.click('.modal-foot button.primary');
    await page.waitForSelector('.picked li code');

    // --- язык и тема без перезапуска ---
    await page.evaluate(() => { location.hash = '#/settings'; });
    await page.selectOption('#set-ui\\.language', 'en');
    await page.waitForFunction(() => document.documentElement.lang === 'en' && document.querySelector('h1').textContent === 'Settings');
    await page.selectOption('#set-ui\\.theme', 'dark');
    await page.waitForFunction(() => document.documentElement.dataset.theme === 'dark');
    const bg = await page.evaluate(() => getComputedStyle(document.body).backgroundColor);
    assert(bg !== 'rgb(244, 246, 248)', 'тёмная тема меняет фон: ' + bg);
    await page.selectOption('#set-ui\\.theme', 'light');
    await page.waitForFunction(() => document.documentElement.dataset.theme === 'light');
    await page.selectOption('#set-ui\\.language', 'ru');
    await page.waitForFunction(() => document.querySelector('h1').textContent === 'Настройки');
    // анимации выключаются
    await page.evaluate(() => fetch('/api/settings', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ values: { 'ui.animations': false } }) }));
    await page.waitForFunction(() => document.documentElement.dataset.anim === 'off');
  } catch (e) {
    fail(e.message);
  }
  await browser.close();
  const uniq = [...new Set(problems)];
  if (uniq.length) fail('консоль браузера: ' + uniq.join(' | '));
  if (!process.exitCode) console.log('E2E M0 OK');
})();
