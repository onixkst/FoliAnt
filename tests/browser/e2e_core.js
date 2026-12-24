// Сквозная проверка в headless-браузере: пауза/продолжение/отмена, ETA, язык и тема, режимы карточки,
// выбор файлов. Запуск: node tests/browser/e2e_core.js "<url с токеном>" "<папка с tests/data/md>"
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

    // --- горячие клавиши: Ctrl+K открывает быстрый переход, Esc закрывает, назначение меняется в настройках ---
    await page.keyboard.press('Control+K');
    await page.waitForSelector('.palette');
    await page.keyboard.type('Настр');
    await page.keyboard.press('Enter');
    await page.waitForFunction(() => location.hash === '#/settings');
    assert(await page.locator('.palette').count() === 0, 'переход закрывает палитру');
    await page.keyboard.press('Control+K');
    await page.waitForSelector('.palette');
    await page.keyboard.press('Escape');
    assert(await page.locator('.palette').count() === 0, 'Esc закрывает палитру');
    await page.locator('.kbd-btn >> nth=2').click();
    await page.keyboard.press('Control+J');
    // асинхронная функция в waitForFunction возвращает Promise (всегда «истину»), поэтому опрашиваем сервер сами
    for (let i = 0; i < 50; i += 1) {
      const saved = await page.evaluate(async () => (await (await fetch('/api/settings')).json()).values['ui.hotkeys']['nav.palette']);
      if (saved === 'Ctrl+J') break;
      assert(i < 49, 'сочетание Ctrl+J не сохранилось на сервере: ' + saved);
      await page.waitForTimeout(100);
    }
    await page.keyboard.press('Control+K');
    assert(await page.locator('.palette').count() === 0, 'старая комбинация больше не работает');
    await page.keyboard.press('Control+J');
    await page.waitForSelector('.palette');
    await page.keyboard.press('Escape');
    await page.waitForFunction(() => !document.querySelector('.palette'));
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
    // от прошлого выбора на странице уже есть .picked li, поэтому ждём закрытия окна и списка из одной папки
    await page.waitForSelector('.picker', { state: 'detached' });
    await page.waitForFunction(() => document.querySelectorAll('.picked li').length === 1);

    // --- перетаскивание: режим браузера/Edge (путей нет) и имитация pywebview (Python присылает пути) ---
    const dropFile = async () => {
      const dt = await page.evaluateHandle(() => { const d = new DataTransfer(); d.items.add(new File(['x'], 'a.pdf')); return d; });
      await page.dispatchEvent('.dropzone', 'drop', { dataTransfer: dt });
    };
    await dropFile();
    await page.waitForFunction(() => /pywebview/.test(document.querySelector('.dropzone [role=status]')?.textContent || ''));
    await page.evaluate(() => { window.pywebview = { api: {} }; });   // «мы внутри pywebview»
    await dropFile();
    await page.evaluate(() => window.__foliantDrop(['D:\\Документы\\a.pdf']));
    await page.waitForFunction(() => [...document.querySelectorAll('.picked li')].some((li) => li.textContent === 'D:\\Документы\\a.pdf'));
    await dropFile();                                                  // Python путей не прислал → подсказка
    await page.waitForSelector('.dropzone [role=status]', { timeout: 6000 });
    await dropFile();
    await page.evaluate(() => window.__foliantDrop([]));
    await page.waitForFunction(() => /Выбрать/.test(document.querySelector('.dropzone [role=status]')?.textContent || ''));
    await page.evaluate(() => { delete window.pywebview; });

    // --- язык и тема без перезапуска ---
    await page.evaluate(() => { location.hash = '#/settings'; });
    await page.selectOption('#set-ui\\.language', 'en');
    await page.waitForFunction(() => document.documentElement.lang === 'en' && document.querySelector('h1').textContent === 'Program settings');
    await page.selectOption('#set-ui\\.theme', 'dark');
    await page.waitForFunction(() => document.documentElement.dataset.theme === 'dark');
    const bg = await page.evaluate(() => getComputedStyle(document.body).backgroundColor);
    assert(bg !== 'rgb(244, 246, 248)', 'тёмная тема меняет фон: ' + bg);
    await page.selectOption('#set-ui\\.theme', 'light');
    await page.waitForFunction(() => document.documentElement.dataset.theme === 'light');
    await page.selectOption('#set-ui\\.language', 'ru');
    await page.waitForFunction(() => document.querySelector('h1').textContent === 'Настройки программы');
    // анимации выключаются
    await page.evaluate(() => fetch('/api/settings', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ values: { 'ui.animations': false } }) }));
    await page.waitForFunction(() => document.documentElement.dataset.anim === 'off');

    // --- выход: диалог, предупреждение о задачах, вызов pywebview-API, «только окно», «полностью» ---
    await page.evaluate(() => { location.hash = '#/lab'; });
    await page.fill('input[type=number] >> nth=0', '40');
    await page.fill('input[type=number] >> nth=1', '0.2');
    await page.click('button:has-text("Запустить") >> nth=0');
    await page.waitForSelector('.task-card .badge.st-running');
    await page.click('.exit-btn');
    await page.waitForSelector('.exit-dialog');
    await page.waitForFunction(() => /Сейчас выполняется 1 задача/.test(document.querySelector('.exit-dialog')?.innerText || ''), null, { timeout: 5000 }).catch(() => { throw new Error('диалог не предупредил о задаче'); });
    await page.keyboard.press('Escape');
    await page.waitForSelector('.exit-dialog', { state: 'detached' });
    // × окна pywebview: Python просит показать диалог событием
    await page.evaluate(() => window.dispatchEvent(new CustomEvent('foliant-exit-request')));
    await page.waitForSelector('.exit-dialog');
    // внутри pywebview выбор уходит в его API, а не в HTTP
    await page.evaluate(() => { window.__exit = null; window.pywebview = { api: { exit: async (a) => { window.__exit = a; } } }; });
    await page.click('.exit-choice >> nth=1');
    await page.waitForSelector('.exit-screen');
    assert(await page.evaluate(() => window.__exit) === 'close_window', 'pywebview.api.exit вызван с close_window');
    assert(/Окно закрыто/.test(await page.locator('.exit-card').innerText()), 'экран «окно закрыто»');
    await page.evaluate(() => { delete window.pywebview; });
    await page.reload();
    await page.waitForSelector('.sidebar');
    // режим браузера: «только окно» → сервер жив, вкладку закрыть нельзя
    await page.click('.exit-btn');
    await page.waitForSelector('.exit-dialog');
    await page.check('.exit-dialog input[type=checkbox]');
    await page.click('.exit-choice >> nth=1');
    await page.waitForSelector('.exit-screen');
    assert(/вкладку/.test(await page.locator('.exit-card').innerText()), 'в браузере: подсказка закрыть вкладку');
    const st = await page.evaluate(async () => (await (await fetch('/api/app/state')).json()));
    assert(st.background === true, 'сервер в фоне');
    const saved = await page.evaluate(async () => (await (await fetch('/api/settings')).json()).values['app.close_action']);
    assert(saved === 'background', 'выбор запомнен в настройках: ' + saved);
    await page.reload();
    await page.waitForSelector('.sidebar');
    await page.click('.exit-btn');
    await page.click('.exit-choice >> nth=0');
    await page.waitForSelector('.exit-screen');
    assert(/остановлена/.test(await page.locator('.exit-card').innerText()), 'экран «программа остановлена»');
  } catch (e) {
    fail(e.message);
  }
  await browser.close();
  const uniq = [...new Set(problems)];
  if (uniq.length) fail('консоль браузера: ' + uniq.join(' | '));
  if (!process.exitCode) console.log('E2E core OK');
})();
