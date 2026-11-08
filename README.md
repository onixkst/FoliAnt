# FoliAnt

**RU.** Локальная офлайн-программа для Windows: конвертирует документы в Markdown через Docling и ищет по ним локальной моделью Ollama
(полный скан, RAG, гибрид, точные слова). Работает без интернета и без прав администратора; содержимое документов не покидает ПК.
Полное ТЗ — `docs/TZ.md`; устройство программы — `docs/ARCHITECTURE.md`; приёмка на ПК — `docs/CHECKLIST.md`; идеи — `docs/IDEAS.md`.

**EN.** A local, offline Windows app: converts documents to Markdown with Docling and searches them with a local Ollama model
(full scan, RAG, hybrid, exact words). No internet and no administrator rights needed; document contents never leave the PC.
Spec: `docs/TZ.md`; architecture: `docs/ARCHITECTURE.md`; on-PC acceptance: `docs/CHECKLIST.md`; ideas: `docs/IDEAS.md`.

Версия / version: **1.0.0**. Python **3.12.10** (версия задаётся файлом `PYTHON_VERSION`, см. ниже).

---

## Русский

### Возможности
| Раздел | Что делает |
|---|---|
| **Подготовка документов** | Чек-лист установки, конвертация папок и файлов порциями страниц (прогресс, ETA, пауза, продолжение), отчёт качества и переделка страниц с принудительным OCR, привязка исходников. |
| **Анализ документов** | Вопрос по документам в четырёх режимах: **полный скан** (модель читает каждое окно; порт `scan_all.py` с окнами в символах/токенах, проверкой цитат ✔/◐/✖, продолжением, иерархическим итогом), **RAG** (отбор фрагментов по эмбеддингам + ключевой поиск), **гибрид** (модель читает только окна вокруг отобранных мест) и **точные слова** (мгновенно, без модели). Результаты — лента, таблица, лента со ссылками `[файл, стр.]`; встроенный просмотрщик PDF (pdf.js) с подсветкой цитат и слов вопроса, переходом по находкам, тёмной темой страниц и кнопкой «Открыть в программе». Кнопка «Цитата верна» у ложных ✖. **Сравнение 2–4 сторон** (моделей или настроек одной модели) на одних и тех же окнах с таблицей согласия; «Что пропустил бы гибрид?» для готового скана. Шаблоны вопросов и **наборы шаблонов**. Для RAG и гибрида — HyDE и переранжирование моделью. |
| **История** | Все запуски: фильтры, «Повторить» с теми же настройками, «Продолжить», очистка, экспорт результатов в Markdown и Excel (один запуск или вся история одним файлом), сравнение двух запусков. |
| **Память машины** | ОЗУ компьютера (всего, занято, свободно, подкачка), видеокарта и ручной ввод VRAM, память процессов программы и кнопки «Освободить». |
| **Параметры моделей** | Подключение и запуск Ollama, LLM и эмбеддинг-модели, оценка VRAM, параметры с пресетами и справкой «?», карточка «Память». |
| **Настройки программы** | Язык, тема, **готовые профили под ПК** (VRAM + ОЗУ: 8/12/16/24 + 16/32/64 ГБ, 8 ядер), **горячие клавиши** (`Ctrl+Enter`, `Esc`, `Ctrl+K` — переназначаются), пути, **профили настроек** (экспорт/импорт `.json`), диагностика («Скопировать отчёт об окружении»), лицензии. |

Любая долгая работа — задача: прогресс и оценка времени (ETA), пауза, отмена, продолжение после закрытия программы, журнал.
У каждого параметра есть «?» с объяснением и рекомендациями для 8 и 12 ГБ видеопамяти.

### Быстрый старт
1. **Комплект установки** (рекомендуется): распакуйте `FoliAnt-setup` и запустите `Install.bat`. Он спросит папку установки, при необходимости
   поставит Python 3.12.10 (для текущего пользователя, без прав администратора), создаст виртуальное окружение `.venv` и поставит библиотеки из комплекта
   без интернета; затем запускайте программу ярлыком FoliAnt или `Start.bat`. Сборка комплекта — раздел «Комплект установки» ниже.
2. **Из исходников:** установите Python 3.12.10, запустите `Setup.bat` (создаёт `.venv`, один раз нужен интернет), затем `Start.bat`.
3. **Без Ollama и Docling** (знакомство): `Start.bat --demo` — заглушки, данные в `data\demo`.

Docling (отдельное окружение) и Ollama с моделями в комплект **не входят**: программа лишь проверяет их наличие. Для типичной настройки:
в «Подготовке документов» укажите `python.exe` окружения Docling и папку моделей; в «Параметрах моделей» нажмите «Запустить» (или запустите Ollama сами) и выберите LLM
и (для RAG/гибрида) эмбеддинг-модель, лучше многоязычную (`bge-m3`, `qwen3-embedding`).

### Команды
```bat
Start.bat                 :: запуск без окна консоли
Start.bat --console       :: с консолью (отладка)
Start.bat --quit          :: остановить уже запущенную программу
Start.bat --demo          :: демо-режим с заглушками
Start.bat --window auto|pywebview|app|browser   :: способ показа окна
Start.bat --no-window     :: только сервер (печатает адрес)
python tools\verify_env.py --docling-python <python.exe Docling> --scan-check <модель>   :: проверка окружения (пришлите data\verify_report.txt)
```
Закрытие окна — диалог «закрыть полностью» / «только окно, работать в фоне»; в фоне программа показывает значок в трее («Открыть окно», «Выход»), а прогресс задачи виден на кнопке в панели задач Windows. Журнал запуска: `data\logs\start.log`.
Окно: pywebview/WebView2 → Edge/Chrome в режиме приложения → браузер по умолчанию (всё автоматически).

### Если что-то не работает
| Симптом | Что делать |
|---|---|
| «Python not found» | Запустите `Setup.bat` (создаёт `.venv`) или установите программу из комплекта через `Install.bat`. |
| Окно не открылось | Откройте адрес из `data\logs\start.log`; проверьте `Start.bat --console`. |
| «Ollama: не найдена / не запущена» | Раздел «Параметры моделей» → «Запустить», либо укажите `ollama.exe` в «Настройках программы». |
| Docling не найден | «Подготовка документов» → укажите `python.exe` окружения Docling; чек-лист покажет, чего не хватает. |
| Поиск «усёк» текст / предупреждение об усечении | Уменьшите окно или увеличьте `num_ctx` (предупреждение с кнопкой исправления). |
| Видеопамять занята после работы | «Память машины» → «Освободить всё». |
| Процесс не завершился | `Start.bat --quit`; в `data\logs\start.log` видно, какой шаг остановки завис. |
| Нужна помощь | «Настройки программы» → «Диагностика» → «Скопировать отчёт об окружении» (без содержимого документов). |

### Комплект установки
```bash
python tools/build_portable.py --zip                  # на ПК с интернетом (подойдёт и Linux) → dist/FoliAnt-setup(.zip)
python tools/build_portable.py --verify dist/FoliAnt-setup    # проверить готовый комплект
```
Скрипт скачивает официальный установщик Python и Windows-колёса зависимостей (включая pywebview), копирует программу, собирает лицензии, манифест
с хешами и скрипт развёртки `Install.bat` + `install.py`. На целевом Windows-ПК `Install.bat` спрашивает папку, копирует программу, создаёт `.venv`
и ставит колёса офлайн (`pip install --no-index`). Повторный запуск с той же папкой обновляет программу, сохраняя `data\`.
Ключи для установки без вопросов: `Install.bat --target D:\FoliAnt --yes [--no-shortcuts]`.

**Версия Python** задаётся одним файлом `PYTHON_VERSION` (сейчас `3.12.10`). Чтобы перейти на другую версию, измените его и пересоберите комплект;
`python tools/check_wheels.py` заранее покажет, есть ли у зависимостей Windows-колёса для новой версии.

**Логотип и значок.** `static/img/logo.svg` — логотип (боковая панель, вкладка браузера), `static/img/icon.ico` — значок окна и ярлыков.
Чтобы заменить значок: `python tools/make_icons.py новый_логотип.png` (квадратный PNG от 256×256, нужен Pillow).

### Безопасность и офлайн
Сервер слушает только `127.0.0.1` и требует токен сессии; CSP `default-src 'self'` (+ WebAssembly для pdf.js); нет CDN и внешних шрифтов;
Docling запускается с `HF_HUB_OFFLINE=1`; файлы пользователя только читаются (Markdown пишется в папку вывода). Проверки: тесты на уровне сокетов
(`tests/test_offline.py`) и `verify_env` (V13).

### Разработка
```bash
python -m venv .venv && . .venv/bin/activate      # Windows: Setup.bat или .venv\Scripts\activate
pip install -r requirements-dev.txt
python -m pytest                                    # ~580 тестов; браузерные пропускаются без Node/Playwright
python start.py --demo --no-window                  # сервер + адрес со входным токеном
python tools/check_wheels.py                      # есть ли Windows-колёса у зависимостей (версия Python из PYTHON_VERSION)
```
Каталоги: `app/` — сервер (`core/` задачи, ETA, БД, настройки; `api/` HTTP; `scan/` скан и сравнение; `rag/` индекс и поиск; `ollama/`; `docling/`), `static/` —
фронтенд без сборки (`vendor/` — Preact+htm и pdf.js с лицензиями), `i18n/` — словари RU/EN и справка, `workers/` — воркер Docling, `tools/` — сборка комплекта (`installer/` — скрипт развёртки), заглушки и утилиты,
`tests/` — тесты и данные, `reference/` — исходные скрипты `convert_folder.py` и `scan_all.py`, `docs/` — ТЗ, архитектура, чек-лист приёмки, идеи.

---

## English

### Features
**Document analysis** — four modes: *full scan* (the model reads every window; a port of `scan_all.py` with window sizes in characters/tokens, quote verification ✔/◐/✖,
resume, hierarchical final answer), *RAG* (embedding retrieval + keyword search), *hybrid* (the model reads only windows around selected places) and
*exact words* (instant, no model). Results as a feed, a table or a feed with clickable `[file, p.]` links that open the PDF at the right page (pdf.js) with
highlighted quotes. *Model comparison* on the same windows; question templates. **Document preparation** — setup checklist, page-portion conversion with progress/ETA/pause/resume,
quality report, forced-OCR page redo. **Model parameters** — Ollama connection, VRAM estimate, parameters with “?” help. **Machine memory** — RAM (total / used / free), graphics card, memory used by the program with “free” buttons. **History** — filters, repeat with the same
settings, resume, clearing, export to Markdown/Excel. **Program settings** — language, theme, paths, settings profiles (`.json` export/import), diagnostics report, licenses.

### Quick start
1. **Setup package** (recommended): unpack `FoliAnt-setup` and run `Install.bat`: it asks for the install folder, installs Python 3.12.10 for the current user if needed, creates a `.venv` and installs the bundled libraries offline (build the package with `tools/build_portable.py`).
2. **From source:** install Python 3.12.10, run `Setup.bat` once (creates `.venv`, internet needed), then `Start.bat`.
3. **Try without Ollama/Docling:** `Start.bat --demo` (stubs; data in `data\demo`).

Docling (its own environment) and Ollama with models are **not** bundled; the app only checks them. Set the Docling `python.exe` and models folder on the Docling page,
start Ollama on the Model parameters page and pick an LLM and (for RAG/hybrid) a multilingual embedding model (`bge-m3`, `qwen3-embedding`).

### Troubleshooting
See the Russian table above; the log is `data\logs\start.log`; “Program settings → Diagnostics → Copy the environment report” produces a report without document contents.

### Offline & security
Loopback only (`127.0.0.1`) with a session token; strict CSP; no CDN or external fonts; Docling runs with `HF_HUB_OFFLINE=1`; user files are read-only.
Checked by socket-level tests (`tests/test_offline.py`) and `verify_env` V13.

### Development
`pip install -r requirements-dev.txt && python -m pytest` (≈580 tests); `python start.py --demo --no-window`; `python tools/build_portable.py --zip` builds the setup package. The target Python version lives in the `PYTHON_VERSION` file; the app logo and icon are in `static/img/`.
