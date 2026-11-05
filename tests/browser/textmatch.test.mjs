// Проверка чистой логики подсветки: node tests/browser/textmatch.test.mjs
import assert from 'node:assert/strict';
import { findRanges, normalizeMap, buildPageText, splitByItems, segments, mergeRanges, questionTerms, termRanges, subtractRanges } from '../../static/js/viewer/textmatch.js';

const text = 'Раздел 2.\nПитание узла осуществляется от источника напряжением 5 В;\nпотребляемый ток не превышает\n120 мА.\n'
  + 'Для REG\\_0x1F значение по умол-\nчанию равно **0xFF**. Режим «Ёлка» включается кнопкой.';
const cut = (r) => r.map(([a, b]) => text.slice(a, b));

assert.deepEqual(normalizeMap('  А  Б\n\nВ ').norm, 'а б в');
assert.equal(normalizeMap('Ёж').norm, 'еж');
assert.equal(normalizeMap('умол-\nчанию').norm, 'умолчанию');
assert.equal(normalizeMap('REG\\_0x1F').norm, 'reg0x1f');

// точное совпадение, в т. ч. через переводы строк и экранирование markdown
assert.deepEqual(cut(findRanges(text, 'потребляемый ток не превышает 120 мА')), ['потребляемый ток не превышает\n120 мА']);
assert.deepEqual(cut(findRanges(text, 'для reg_0x1f значение по умолчанию равно 0xff')),
  ['Для REG\\_0x1F значение по умол-\nчанию равно **0xFF']);
assert.deepEqual(cut(findRanges(text, 'режим «елка» включается кнопкой')), ['Режим «Ёлка» включается кнопкой']);
// многоточие: каждая часть отдельно
assert.equal(findRanges(text, 'Питание узла осуществляется ... напряжением 5 В').length, 2);
// «почти»: одна цифра иная — подсвечиваются крупные куски
const near = cut(findRanges(text, 'Питание узла осуществляется от источника напряжением 6 В'));
assert.ok(near.length >= 1 && near.some((s) => s.startsWith('Питание узла')), JSON.stringify(near));
// нет совпадений
assert.deepEqual(findRanges(text, 'совершенно другое про турбины'), []);
assert.deepEqual(findRanges(text, ''), []);
// все вхождения
assert.equal(findRanges('аб вг аб вг аб', 'аб').length, 3);

// элементы текстового слоя pdf.js
const items = ['Питание узла осущест-', 'вляется от источника ', 'напряжением 5 В', 'Ток 120 мА'];
const { text: page, offsets } = buildPageText(items);
assert.ok(page.includes('осущест-­вляется'));
const ranges = findRanges(page, 'питание узла осуществляется от источника напряжением 5 В');
assert.equal(ranges.length, 1);
const parts = splitByItems(ranges, items, offsets);
assert.deepEqual(parts.map((p) => p.item), [0, 1, 2]);
assert.deepEqual(parts[0], { item: 0, from: 0, to: items[0].length });
assert.equal(splitByItems(findRanges(page, 'Ток 120'), items, offsets)[0].item, 3);

// сегменты для Markdown
assert.deepEqual(segments('abcdef', [[1, 3], [2, 4]]), [{ text: 'a', hit: false }, { text: 'bcd', hit: true }, { text: 'ef', hit: false }]);
assert.deepEqual(mergeRanges([[5, 7], [0, 2], [2, 3]]), [[0, 3], [5, 7]]);
console.log('TEXTMATCH OK');

// слова вопроса: основы без служебных слов, подсветка с начала слова
assert.deepEqual(questionTerms('Какие параметры питания и напряжением 5 В?', ['какие']), ['парамет', 'питан', 'напряжени']);
const tt = 'Напряжение питания 5 В; напряжением, перенапряжение';
assert.deepEqual(termRanges(tt, ['напряжени']).map(([a, b]) => tt.slice(a, b)), ['Напряжение', 'напряжением']);
assert.deepEqual(subtractRanges([[0, 5], [10, 12]], [[3, 6]]), [[10, 12]]);
