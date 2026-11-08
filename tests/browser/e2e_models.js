// Сквозная проверка разделов «Параметры моделей» и «Память машины» в headless-Chromium (демо-режим: заглушка Ollama, без nvidia-smi).
// node tests/browser/e2e_models.js "<url с токеном>" "<адрес заглушки Ollama>"
const { chromium } = require('playwright');
const fail = (msg) => { console.error('FAIL: ' + msg); process.exitCode = 1; };
const assert = (cond, msg) => { if (!cond) throw new Error(msg); };
let step = 'start';

(async () => {
  const [url, fake] = process.argv.slice(2);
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
    await page.evaluate(() => { location.hash = '#/models'; });
    await page.waitForFunction(() => /Подключено, версия/.test(document.querySelector('.conn-row')?.innerText || ''), null, { timeout: 15000 });
    await page.waitForSelector('.models-table');
    const llmRows = await page.locator('.models-table').first().locator('tbody tr').allInnerTexts();
    assert(llmRows.some((r) => r.includes('qwen3:8b')) && llmRows.some((r) => r.includes('gemma3:12b')), 'таблица LLM: ' + llmRows);
    const embRows = await page.locator('.models-table').nth(1).locator('tbody tr').allInnerTexts();
    assert(embRows.some((r) => r.includes('bge-m3')) && embRows.some((r) => r.includes('nomic-embed-text')), 'таблица эмбеддингов');
    assert(/Ollama 0\.0\.0-fake/.test(await text('.ollama-status')), 'статус Ollama в левом меню');

    step = 'видеокарта не определена';
    // видеокарта теперь в разделе «Память машины»: не определена → ручной ввод VRAM
    assert(await page.locator('.card:has(h2:has-text("Видеокарта"))').count() === 0, 'видеокарты больше нет на странице моделей');
    await page.evaluate(() => { location.hash = '#/memory'; });
    await page.waitForSelector('.card:has(h2:has-text("Видеокарта"))');
    assert(/Видеокарта не определена/.test(await text('.card:has(h2:has-text("Видеокарта"))')), 'GPU не определена');
    await page.fill('input.narrow', '8');
    await page.press('input.narrow', 'Tab');
    step = 'ОЗУ и память программы';
    await page.waitForSelector('.ram-stats');
    const ramText = await text('.ram-stats');
    assert(/Всего/.test(ramText) && /Занято/.test(ramText) && /Свободно/.test(ramText), 'подробности ОЗУ: ' + ramText);
    assert(await page.locator('.card:has(h2:has-text("Память, занятая программой"))').count() === 1, 'карточка памяти программы');
    assert(/Память машины/.test(await text('.sidebar a.active')), 'активный пункт меню');
    step = 'полоса VRAM';
    // видеокарта определена (подмена ответа): полоса занятой видеопамяти, как у ОЗУ
    await page.route('**/api/gpu*', (r) => r.fulfill({ json: { state: 'ok', gpus: [{ index: 0, name: 'Test GPU', total_mb: 8192, free_mb: 1200 }],
      index: 0, manual_vram_gb: 0, held_by_ollama_gb: 0, message: '' } }));
    await page.click('.card:has(h2:has-text("Видеокарта")) button:has-text("Обновить")');
    await page.waitForSelector('.gpu-row');
    const vramBar = page.locator('.progress[aria-label="Занято VRAM"]');
    assert(await vramBar.getAttribute('aria-valuenow') === '85', 'VRAM занято 85 %');
    assert(await vramBar.locator('.progress-fill.fill-warn').count() === 1, 'от 80 % полоса жёлтая');
    assert(/занято: 6\.8/.test(await text('.gpu-row')), 'подробности VRAM: ' + await text('.gpu-row'));
    await page.unroute('**/api/gpu*');
    await page.click('.card:has(h2:has-text("Видеокарта")) button:has-text("Обновить")');
    await page.waitForFunction(() => !document.querySelector('.gpu-row'));
    await page.evaluate(() => { location.hash = '#/models'; });
    await page.waitForSelector('.models-table');

    step = 'выбор активной LLM';
    // выбор активной LLM → оценка VRAM
    await page.selectOption('#sel-llm', 'qwen3:8b');
    await page.waitForFunction(() => /влезет с запасом/.test(document.querySelector('.vram-head')?.innerText || ''), null, { timeout: 10000 });
    assert(/Веса модели/.test(await text('.vram')) && /KV-кэш при контексте 8192/.test(await text('.vram')), 'разбивка памяти');
    assert(/приблизительно/.test(await text('.vram-head')), 'оценка подписана приблизительной');

    step = 'параметры: пресет';
    // параметры: пресет «Точно», ручное изменение → «Свой», огромный контекст → красный светофор и автоисправление
    await page.click('.params-head button.seg:has-text("Точно")');
    await page.waitForFunction(() => document.querySelector('#param-temperature')?.value === '0');
    await page.fill('#param-temperature', '0.3');
    await page.waitForSelector('.params-head button.seg.active:has-text("Свой")');
    await page.fill('#param-num_ctx', '32768');
    await page.waitForFunction(() => /не влезет/.test(document.querySelector('.vram-head')?.innerText || ''), null, { timeout: 10000 });
    await page.waitForSelector('.warn-item:has-text("Не хватает видеопамяти")');
    await page.click('.warn-fix button:has-text("Поставить num_ctx")');
    await page.waitForFunction(() => Number(document.querySelector('#param-num_ctx').value) < 32768);
    await page.waitForFunction(() => !/не влезет/.test(document.querySelector('.vram-head')?.innerText || ''), null, { timeout: 10000 });

    step = '«Расширенные»';
    // «Расширенные»: появляются редкие параметры, значения сохраняются на сервере
    assert(await page.locator('#param-top_k').count() === 0, 'top_k скрыт без «Расширенных»');
    await page.check('.params-head input[role=switch]');
    await page.waitForSelector('#param-top_k');
    await page.fill('#param-top_k', '20');
    await page.waitForTimeout(900);
    const saved = (await api('GET', '/settings')).values['model.params'];
    assert(saved.top_k === 20 && saved.temperature === 0.3 && saved.num_ctx < 32768, 'параметры сохранены: ' + JSON.stringify(saved));
    await page.reload();
    await page.waitForSelector('#param-top_k');
    assert(await page.inputValue('#param-top_k') === '20', 'после перезагрузки значение на месте');

    step = 'справка «?»';
    // справка «?» с рекомендацией под видеокарту
    await page.click('.param-row:has(#param-num_ctx) .help-btn');
    await page.waitForSelector('.help-panel');
    await page.waitForFunction(() => /Обнаружено: .*8 ГБ/.test(document.querySelector('.help-panel')?.innerText || ''));
    assert(/8192 для моделей около 8B/.test(await text('.help-panel')), 'рекомендация для 8 ГБ');
    await page.keyboard.press('Escape');

    step = 'активная эмбеддинг-модель';
    // активная эмбеддинг-модель, пометка вида вручную
    await page.waitForSelector('.models-table');
    await page.locator('.models-table').nth(1).locator('tr:has-text("bge-m3") button:has-text("Сделать активной")').click();
    await page.waitForFunction(() => document.querySelector('#sel-embed').value === 'bge-m3:latest');
    await page.locator('.models-table').first().locator('tr:has-text("gemma3:12b") button:has-text("Это эмбеддинг")').click();
    await page.waitForFunction(() => [...document.querySelectorAll('.models-table')[1]?.querySelectorAll('tbody tr') || []].some((r) => r.innerText.includes('gemma3:12b')));

    step = 'загруженная модель';
    // загруженная модель видна в «Загружено сейчас» и выгружается
    await fetch(fake + '/api/chat', { method: 'POST', body: JSON.stringify({ model: 'qwen3:8b', messages: [], keep_alive: '5m' }) });   // из Node: CSP страницы внешних запросов не пропустит
    await page.waitForSelector('.card:has(h2:has-text("Загружено сейчас")) tbody tr', { timeout: 15000 });
    await page.click('.card:has(h2:has-text("Загружено сейчас")) tbody tr button:has-text("Выгрузить")');
    await page.waitForSelector('.card:has(h2:has-text("Загружено сейчас")):has-text("нет ни одной модели")', { timeout: 15000 });

    step = 'переменные сервера';
    // переменные сервера: сервер запущен не программой → только подсказка
    assert(/запущен не программой/.test(await text('.card:has(h2:has-text("Параметры сервера Ollama"))')), 'подсказка про внешний сервер');

    step = 'английский язык';
    // английский язык: страница полностью переводится
    await api('PUT', '/settings', { values: { 'ui.language': 'en' } });
    await page.reload();
    await page.waitForSelector('.models-table');
    assert(/Active models/.test(await text('main')) && /Model run parameters/.test(await text('main')), 'английский интерфейс раздела');
    await api('PUT', '/settings', { values: { 'ui.language': 'ru' } });
  } catch (e) { fail(`[шаг: ${step}] ` + e.message); }
  await browser.close();
  const uniq = [...new Set(problems)];
  if (uniq.length) fail('консоль браузера: ' + uniq.join(' | '));
  if (!process.exitCode) console.log('E2E models OK');
})();
