// Сквозная проверка раздела «Docling» в демо-режиме (заглушка воркера): чек-лист, список файлов, настройки, конвертация,
// отчёт качества, «отметить как нормальную», «переделать страницы с принудительным OCR».
// node tests/browser/e2e_docling.js "<url>" "<папка с PDF>"
const { chromium } = require('playwright');
const fail = (msg) => { console.error('FAIL: ' + msg); process.exitCode = 1; };
const assert = (cond, msg) => { if (!cond) throw new Error(msg); };
let step = 'start';

(async () => {
  const [url, pdfDir] = process.argv.slice(2);
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
  const problems = [];
  page.on('console', (m) => { if (['error', 'warning'].includes(m.type())) problems.push(m.text()); });
  page.on('pageerror', (e) => problems.push(e.message));
  const text = (sel) => page.locator(sel).first().innerText();
  const api = (method, path, body) => page.evaluate(async ([m, p, b]) => {
    const r = await fetch('/api' + p, { method: m, headers: { 'Content-Type': 'application/json' }, body: b ? JSON.stringify(b) : undefined });
    return r.json();
  }, [method, path, body]);
  try {
    await page.goto(url);
    await page.waitForSelector('.sidebar');
    await page.evaluate(() => { location.hash = '#/docling'; });

    step = 'чек-лист установки';
    await page.waitForSelector('.check-list li', { timeout: 30000 });
    const checks = await page.locator('.check-item').allInnerTexts();
    assert(checks.some((c) => /Docling/.test(c)) && checks.some((c) => /порциями страниц/.test(c)), 'пункты чек-листа: ' + checks.join(' | '));
    assert(await page.locator('.check-item.st-ok').count() >= 6, 'большинство пунктов ✔');
    await page.click('button:has-text("Пробная инициализация")');
    await page.waitForSelector('.task-error.ok-box', { timeout: 30000 });

    step = 'выбор папки и список файлов';
    await page.fill('.path-input >> nth=0', pdfDir);
    await page.press('.path-input >> nth=0', 'Enter');
    await page.waitForSelector('.files-table tbody tr');
    const rows = await page.locator('.files-table tbody tr').allInnerTexts();
    assert(rows.length === 3 && rows.some((r) => r.includes('en_guide.pdf')) && rows.some((r) => r.includes('mixed.pdf')), 'три PDF: ' + rows.join('|'));
    await page.waitForFunction(() => /13 страниц/.test(document.querySelector('.summary')?.innerText || ''), null, { timeout: 10000 });
    assert(/новый/.test(rows[0]), 'состояние «новый»');

    step = 'настройки конвертации';
    await page.waitForSelector('.opt-row');
    assert(await page.locator('.opt-row').count() >= 15, 'настройки построены по спецификации');
    await page.check('.opt-row:has-text("de") input[type=checkbox] >> nth=0').catch(() => {});
    await page.fill('.opt-row:has-text("Порция страниц") input', '3');
    await page.waitForTimeout(900);
    const saved = (await api('GET', '/settings')).values['docling.options'];
    assert(saved.portion_pages === 3 && saved.ocr_langs.includes('ru'), 'настройки сохранены: ' + JSON.stringify(saved));
    await page.click('.opt-row:has-text("Порция страниц") .help-btn');
    await page.waitForSelector('.help-panel');
    assert(/порциями/.test(await text('.help-panel')), 'справка по параметру');
    await page.keyboard.press('Escape');

    step = 'запуск конвертации';
    await page.click('button:has-text("Конвертировать")');
    await page.waitForSelector('.task-card');
    await page.waitForSelector('.task-card .badge.st-done', { timeout: 60000 });
    assert(/13/.test(await text('.task-card .progress-text')), 'прогресс по страницам: ' + await text('.task-card .progress-text'));
    await page.waitForSelector('.doc-row', { timeout: 10000 });
    const docRows = await page.locator('.doc-row').allInnerTexts();
    assert(docRows.length === 3, 'в списке документов 3 записи: ' + docRows.length);

    step = 'отчёт качества';
    const mixed = page.locator('.doc-row:has-text("mixed")');
    assert(/подозрительн/.test(await mixed.innerText()), 'у mixed есть подозрительная страница');
    await mixed.locator('button[aria-label="Показать страницы"]').click();
    await page.waitForSelector('.pages-table tbody tr');
    const prow = page.locator('.pages-table tbody tr:has-text("без текста")');
    assert(await prow.count() === 1, 'страница без текста помечена');
    await prow.locator('input[type=checkbox]').check();
    await page.click('button:has-text("Отметить как нормальную")');
    await page.waitForSelector('.pages-table .flag-ok');
    assert(/нормально/.test(await mixed.innerText()), 'светофор стал зелёным после «нормальная»');
    await page.click('.pages-table tbody tr >> nth=0 >> button:has-text("Показать текст")');
    await page.waitForSelector('.modal .mono-box');
    await page.waitForFunction(() => /Mixed document|Смешанный/.test(document.querySelector('.modal .mono-box')?.innerText || ''), null, { timeout: 10000 });
    await page.keyboard.press('Escape').catch(() => {});
    await page.click('.modal .icon-btn');

    step = 'переделка страниц';
    await prow.locator('input[type=checkbox]').check();
    await page.click('button:has-text("Переделать выбранные страницы")');
    for (let i = 0; i < 120; i++) {                       // ждём завершения задачи «переделка страниц» (в интерфейсе остаётся одна карточка)
      const t = (await api('GET', '/tasks?limit=5')).tasks.find((x) => x.kind === 'docling.redo_pages');
      if (t && t.state === 'done') break;
      assert(!t || !['failed', 'canceled'].includes(t.state), 'redo завершилась с ' + t?.state);
      await page.waitForTimeout(500);
    }
    const doc = (await api('GET', '/docling/docs')).docs.find((d) => d.md_path.includes('mixed'));
    const p3 = await api('GET', `/docling/docs/${doc.id}/page/3`);
    assert(p3.exists && /OCR/.test(p3.text), 'страница 3 переделана: ' + JSON.stringify(p3));

    step = 'английский язык';
    await api('PUT', '/settings', { values: { 'ui.language': 'en' } });
    await page.reload();
    await page.waitForSelector('.files-table, .opt-row');
    assert(/Docling installation/.test(await text('main')) && /Conversion settings/.test(await text('main')), 'английский интерфейс раздела');
    await api('PUT', '/settings', { values: { 'ui.language': 'ru' } });
  } catch (e) {
    fail(`[шаг: ${step}] ` + e.message);
    if (process.env.E2E_SHOT) await page.screenshot({ path: process.env.E2E_SHOT, fullPage: true });
  }
  await browser.close();
  const uniq = [...new Set(problems)];
  if (uniq.length) fail('консоль браузера: ' + uniq.join(' | '));
  if (!process.exitCode) console.log('E2E docling OK');
})();
