# DocLens

Локальная офлайн-программа для Windows: конвертация документов в Markdown через Docling и поиск по ним локальной моделью Ollama
(полный скан, RAG, гибрид). Полное ТЗ — `TZ.md`; архитектурные решения — `DECISIONS.md`.

*A local, offline Windows app: convert documents to Markdown with Docling and search them with a local Ollama model (full scan, RAG, hybrid). Spec: `TZ.md`; decisions: `DECISIONS.md`.*

**Статус / Status:** этапы **M0** (каркас), **M1** (модели), **M2** (Docling), **M3** (полный скан) и **M4** (индекс, RAG, гибрид, точные слова). Работают: сервер, движок задач (очередь, пауза, отмена, продолжение, ETA), интерфейс (RU/EN, темы), выбор файлов, демо-режим; раздел «Модели»: подключение и запуск Ollama, список LLM/эмбеддинг-моделей, «Загружено сейчас», видеокарта, параметры запуска с пресетами и справкой, оценка VRAM, предупреждения. Раздел «Docling»: чек-лист установки, список файлов, конвертация порциями страниц с прогрессом и паузой, отчёт качества, переделка страниц с принудительным OCR, привязка исходников. Раздел «Поиск»: **полный скан** (порт `scan_all.py` с улучшениями — окна в символах/токенах, проверка цитат, продолжение, иерархический итог), результаты в трёх видах и встроенный просмотрщик PDF (pdf.js, подсветка цитат). Индекс (чанки, эмбеддинги, ключевой поиск FTS5): режимы **RAG**, **Гибрид** (модель читает только окна вокруг отобранных мест; «Расширить до полного скана») и **Точные слова** (мгновенно, без модели).

## Запуск / Run

```bat
Setup.bat           :: один раз: установка библиотек (нужен интернет), включая pywebview для окна приложения
Start.bat --demo
Start.bat --quit    :: остановить уже запущенную программу
```

`--demo` поднимает заглушки Ollama и Docling (моделей и GPU не нужно); данные демо лежат в `data\demo`. Без `--demo` программа работает с реальной Ollama (адрес в настройках).
`Start.bat` запускает программу **без окна консоли** (его нельзя закрыть случайно); с консолью — `Start.bat --console`. Закрытие окна: диалог «закрыть полностью» / «только окно, работать в фоне» (вернуть окно: повторный `Start.bat`; выйти: кнопка «Выход» или `Start.bat --quit`).
Параметры: `--window auto|pywebview|app|browser`, `--no-window`, `--idle-exit N`, `--port N`, `--data-dir PATH`.

Проверка окружения (пришлите `data\verify_report.txt`): `python tools\verify_env.py --docling-python <python.exe Docling>` — подробности в `VERIFY_ON_PC.md`.

## Разработка / Development

```bash
python -m venv .venv && . .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
python -m pytest                                    # все тесты (браузерные пропускаются без Node/Playwright)
python start.py --demo --no-window                  # сервер + адрес со входным токеном
python tools/check_wheels.py --python 3.12          # есть ли Windows-колёса у зависимостей
python tools/gen_testdata.py                        # пересоздать tests/data
```

Каталоги: `app/` — сервер (`core/` — задачи, ETA, БД, настройки; `api/` — HTTP; `demo/` — демо-режим), `static/` — фронтенд без сборки
(`vendor/` — Preact+htm с лицензиями), `i18n/` — словари RU/EN и справка, `tools/` — заглушки и утилиты, `tests/` — тесты и данные,
`reference/` — исходные скрипты `convert_folder.py` и `scan_all.py`.
