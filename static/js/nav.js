// Разделы главного меню в порядке показа. Название раздела — i18n-ключ `nav.<id>`; сама страница подключается в main.js.
export const DEFAULT_PAGE = 'search';

export const NAV_PAGES = [
  { id: 'docling', icon: 'docling' },
  { id: 'search', icon: 'search' },
  { id: 'history', icon: 'history' },
  { id: 'memory', icon: 'memory' },
  { id: 'models', icon: 'models' },
  { id: 'settings', icon: 'settings' },
  { id: 'lab', icon: 'lab', devOnly: true },
];

// Лаборатория видна только в демо-режиме и режиме разработки.
export const visiblePages = (sys) => NAV_PAGES.filter((p) => !p.devOnly || sys.demo || sys.dev);
