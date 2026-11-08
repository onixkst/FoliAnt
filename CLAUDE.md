# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

FoliAnt — локальная офлайн-программа для Windows: конвертирует документы в Markdown через Docling и ищет по ним локальной моделью Ollama (полный скан, RAG, гибрид, точные слова). Код, комментарии, документация и тексты интерфейса — на русском; идентификаторы — на английском. Требования — `docs/TZ.md`, устройство — `docs/ARCHITECTURE.md`. Название и версия задаются только в `app/__init__.py` (`APP_NAME`, `__version__`; производные `APP_SLUG`, `APP_TAG`, `get_logger()`): не пишите имя программы строкой — в Python берите оттуда, в сообщения консоли — `app/console.py::say` (формат `Название@Версия: текст`), в JS — `state.sys.name`, в текстах i18n — `{app}` / `{version}`, в `.bat` — `%APP_TAG%`; это проверяет `tests/test_branding.py`.

## Команды

Целевой Python — версия из файла `PYTHON_VERSION` (3.12.10); это единственный источник версии для сборки, `Setup.bat` и `tools/check_wheels.py`.

```bash
python -m venv .venv && . .venv/bin/activate      # Windows: Setup.bat создаёт .venv
pip install -r requirements-dev.txt
python start.py --demo --no-window                # сервер с заглушками Ollama/Docling, печатает URL с токеном
python -m pytest                                  # ~660 тестов, ≈5–6 мин; настроен через pytest.ini (asyncio_mode=auto)
python -m pytest tests/test_compare.py -q         # один файл
python -m pytest tests/test_compare.py -k three_sides   # один тест
python -m pytest tests/test_browser.py -k core    # сквозные тесты в Chromium (нужны Node + Playwright, иначе пропускаются)
node tests/browser/textmatch.test.mjs             # чистая логика подсветки (без браузера)
python tools/build_portable.py --zip              # комплект установки dist/FoliAnt-setup (качает Python и колёса; нужен интернет)
python tools/build_portable.py --verify dist/FoliAnt-setup
python tools/check_wheels.py                      # есть ли Windows-колёса у зависимостей для версии из PYTHON_VERSION
python tools/make_icons.py [logo.png]             # пересобрать static/img/icon.ico из icon.png (нужен Pillow)
python tools/gen_licenses.py --from dist/FoliAnt-setup/program/LICENSES   # обновить THIRD_PARTY_LICENSES.txt
```

Линтера и форматтера в проекте нет. Не запускайте несколько `pytest` параллельно: браузерные тесты чувствительны к нагрузке.

## Архитектура

**Процессы.** `start.py` поднимает FastAPI-сервер (`app/main.py`, `app/server.py`) на `127.0.0.1` со случайным портом и токеном сессии (`app/security.py`), затем открывает окно: pywebview → Edge/Chrome `--app` → браузер (`app/launcher.py`, `app/desktop.py`). Docling работает **отдельным процессом** `workers/docling_worker.py` из чужого окружения (JSON-lines по stdin/stdout, `app/docling/worker_manager.py`); в процесс сервера Docling и torch не импортируются. Ollama — внешний HTTP-сервис, все обращения идут через `app/ollama/client.py`. Единственный экземпляр определяется по `data/instance.json` (`app/instance.py`); «вернуть окно» = новый процесс `start.py`.

**Задачи — центральная абстракция** (`app/core/tasks.py`): конвертация, индексация, скан, RAG, сравнение — всё `TaskKind` с `TaskContext` (прогресс, ETA, лог, контрольные точки в SQLite, пауза на границе шага, продолжение после перезапуска). Одна «тяжёлая» задача за раз, остальные в очереди. События идут в браузер через SSE (`app/core/events.py` → `static/js/events.js`). Новая долгая операция регистрируется в `app/main.py` (`tasks.register(...)`).

**Поиск** (`app/scan`, `app/rag`, `app/api/search_api.py`): `ScanRun` (`app/scan/engine.py`) режет документы на окна, читает их моделью, проверяет цитаты, собирает итог. Режим «гибрид» берёт окна у `rag/hybrid.py::select_spans` (эмбеддинги + FTS5, опционально HyDE/rerank из `rag/boost.py`). Сравнение (`scan/compare.py`) запускает несколько `ScanRun` с метками A–D на одной выборке окон; результаты хранятся под ключами `<task_id>:<метка>`. Нарезка окон и пейджер страниц **должны совпадать с `reference/scan_all.py`** — это проверяют тесты, не меняйте формат `стр. 3-5`.

**Данные и настройки.** SQLite в WAL (`data/app.db`), схема меняется только добавлением строк в конец `MIGRATIONS` (`app/core/migrations.py`). Все настройки и их значения по умолчанию описаны в одном реестре `DEFINITIONS` (`app/core/settings.py`); параметры модели, скана, RAG, Docling, сравнения лежат в своих `options.py`/`params.py` и подключаются как JSON-настройки с валидаторами. Профили (`app/profiles.py`) и встроенные профили под железо (`app/hardware_profiles.py`) накладываются через `SettingsStore.set_many`.

**Фронтенд** — ES-модули без сборки (`static/`, Preact + htm из `static/vendor/`, pdf.js там же). Глобальное состояние — `static/js/store.js`; страницы в `static/js/pages/`, компоненты в `components/`; порядок, значки и видимость пунктов меню — в `static/js/nav.js` (меню, быстрый переход Ctrl+K и маршрут по умолчанию читают его). Страница держит в себе только разметку: логика — в хуке (`static/js/search-run.js` для «Анализа документов»), крупные блоки — в `components/<страница>/`; общие мелочи — `ParamRow`, `UsageBar` (`components/common.js`) и `reportError(e)` (`store.js`), хуки вызывайте до любого раннего `return`. CSP запрещает инлайновые скрипты и внешние ресурсы. **Все видимые тексты — только в `i18n/ru.json` и `en.json`** (плюс `help.*.json` для справки «?»); `tests/test_i18n_static.py` проверяет паритет ключей, отсутствие кириллицы в JS/Python-строках интерфейса и что для каждого параметра есть справка. После добавления ключа JSON сортируется по ключам.

**Windows-специфика** изолирована в `app/platform_win.py` (+ `desktop.py`) и тестируется подменой платформы/`ctypes`-объектов на Linux. Завершение: `app/exitguard.py` (сторож принудительного выхода, задание «убить потомков»); значок в трее — `app/tray.py` (pystray, необязателен).

**Упаковка.** `tools/build_portable.py` собирает комплект: `program/` + официальный установщик Python + `wheels/` + `Install.bat`/`install.py` (из `tools/installer/`), которые создают `.venv` и ставят колёса офлайн. `Start.bat` берёт `.venv\Scripts\pythonw.exe` первым. Платформенные зависимости (pywebview, pystray, pillow) скачиваются отдельно — см. `WIN_ONLY`/`WIN_EXTRAS` в `tools/check_wheels.py`.

## Соглашения

- `.bat`-файлы — только ASCII и CRLF (`.gitattributes`); cmd.exe портит UTF-8.
- В комментариях и docstring — 1–2 предложения «что это и для чего»; без ссылок на пункты ТЗ, этапы разработки и без упоминаний, что код написан ИИ.
- Заглушки для тестов и демо-режима: `tools/fake_ollama.py`, `tools/fake_docling_worker.py` (`--demo` и фикстуры `tests/conftest.py`); тесты не требуют реальных Ollama, Docling и GPU. Слепки реальных ответов Ollama — `tests/data/real/`.
- Интерфейс, зависящий от времени (`useEffect` регистрирует обработчик после отрисовки), в e2e-тестах даёт гонки: обработчики, на которые нажимают сразу после появления элемента (например `Esc`), регистрируйте синхронно.
