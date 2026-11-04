# static/vendor

Сторонние файлы, лежащие в проекте (никаких CDN). Получены разово через `npm pack` и скопированы без изменений.

| Файл | Пакет | Версия | Лицензия |
|---|---|---|---|
| `preact-htm.js` | `htm/preact/standalone.module.js` (htm + встроенный Preact) | htm 3.1.1 | Apache-2.0 (htm), MIT (Preact) — см. `licenses/` |

| `pdfjs/pdf.min.mjs`, `pdfjs/pdf.worker.min.mjs` | `pdfjs-dist/build/` | 6.5.438 | Apache-2.0 — `pdfjs/LICENSE` |
| `pdfjs/cmaps/`, `pdfjs/standard_fonts/`, `pdfjs/iccs/` | `pdfjs-dist/` | 6.5.438 | Apache-2.0 (cmaps), лицензии шрифтов — в папке шрифтов |
| `pdfjs/wasm/` | `pdfjs-dist/wasm/` (без `*_nowasm_fallback.js`) | 6.5.438 | Apache-2.0 / BSD (OpenJPEG, JBIG2, qcms, QuickJS — `LICENSE_*` рядом) |

pdf.js нужен встроенному просмотрщику PDF (п. 9.4 ТЗ). Для WebAssembly-декодеров в CSP разрешён `'wasm-unsafe-eval'`
(обычный `eval` остаётся запрещённым). Обновление: распаковать новый `pdfjs-dist` и повторить копирование выше.
