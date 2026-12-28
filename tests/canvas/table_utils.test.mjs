import test from 'node:test';
import assert from 'node:assert/strict';
import tables from '../../extension/table_utils.js';

test('paste parser preserves tab-delimited table rows and columns in order', () => {
  const blocks = tables.parseTableBlocks(
    'Intro paragraph.\n\nMetric\t2023\t2024\nRevenue\t120\t150\nCost\t80\t92\n\nAfter paragraph.'
  );
  assert.equal(blocks.length, 3);
  assert.equal(blocks[0], 'Intro paragraph.');
  assert.equal(blocks[2], 'After paragraph.');
  assert.equal(blocks[1].type, 'table');
  assert.deepEqual(blocks[1].table.header, ['Metric', '2023', '2024']);
  assert.deepEqual(blocks[1].table.rows, [
    ['Revenue', '120', '150'],
    ['Cost', '80', '92'],
  ]);
});

test('paste parser recognizes markdown pipe tables', () => {
  const blocks = tables.parseTableBlocks(
    '| Metric | 2023 | 2024 |\n| --- | --- | --- |\n| Revenue | 120 | 150 |\n| Cost | 80 | 92 |'
  );
  assert.equal(blocks.length, 1);
  assert.equal(blocks[0].type, 'table');
  assert.deepEqual(blocks[0].table.rows[1], ['Cost', '80', '92']);
});

test('serialized table keeps a rectangular markdown representation', () => {
  const markdown = tables.tableToMarkdown({
    title: 'Results',
    header: ['Metric', '2023'],
    rows: [['Revenue', '120'], ['Cost', '80']],
  });
  assert.match(markdown, /^Results\n\n\| Metric \| 2023 \|/);
  assert.match(markdown, /\| Revenue \| 120 \|/);
  const reparsed = tables.parseTableBlocks(markdown);
  assert.equal(reparsed.length, 2);
  assert.equal(reparsed[0], 'Results');
  assert.deepEqual(reparsed[1].table.rows[0], ['Revenue', '120']);
});

test('ordinary blank-line paste blocks are unchanged', () => {
  const raw = 'First paragraph.\n\nSecond paragraph\nwith a soft line break.';
  assert.deepEqual(
    tables.parseTableBlocks(raw),
    raw.split(/\n\s*\n+/).map(s => s.trim()).filter(Boolean),
  );
});

test('normalization pads ragged copied rows instead of dropping cells', () => {
  const table = tables.normalizeTable({
    header: ['Metric', '2023'],
    rows: [['Revenue', '120', '140'], ['Cost', '80']],
  });
  assert.deepEqual(table.header, ['Metric', '2023', '']);
  assert.deepEqual(table.rows, [
    ['Revenue', '120', '140'],
    ['Cost', '80', ''],
  ]);
});

test('paste parser preserves a blank leading spreadsheet header', () => {
  const blocks = tables.parseTableBlocks('\t2023\t2024\nRevenue\t120\t150\nCost\t80\t92');
  assert.equal(blocks.length, 1);
  assert.deepEqual(blocks[0].table.header, ['', '2023', '2024']);
  assert.deepEqual(blocks[0].table.rows[0], ['Revenue', '120', '150']);
});

function fakeCell(text, options = {}) {
  return {
    innerText: text,
    textContent: text,
    localName: options.tag || 'td',
    colSpan: options.colSpan || 1,
    rowSpan: options.rowSpan || 1,
    scope: options.scope || '',
    getAttribute: name => (name === 'scope' ? (options.scope || null) : null),
  };
}

function fakeTable(rows, headRowCount = 0) {
  return {
    rows: rows.map((cells, index) => ({
      cells,
      parentElement: { localName: index < headRowCount ? 'thead' : 'tbody' },
    })),
    caption: null,
    parentElement: null,
    closest: () => null,
  };
}

test('HTML extraction expands merged cells into their visual columns', () => {
  const table = tables.extractHtmlTable(fakeTable([
    [fakeCell('Metric', { tag: 'th', rowSpan: 2 }), fakeCell('2024', { tag: 'th', colSpan: 2 })],
    [fakeCell('min', { tag: 'th' }), fakeCell('max', { tag: 'th' })],
    [fakeCell('Revenue'), fakeCell('120'), fakeCell('150')],
  ]));
  assert.deepEqual(table.header, ['Metric', '2024 / min', '2024 / max']);
  assert.deepEqual(table.rows, [['Revenue', '120', '150']]);
});

test('HTML extraction keeps rowspan labels with their spanned rows', () => {
  const table = tables.extractHtmlTable(fakeTable([
    [fakeCell('Quarter', { tag: 'th' }), fakeCell('Revenue', { tag: 'th' })],
    [fakeCell('Q1', { rowSpan: 2 }), fakeCell('120')],
    [fakeCell('130')],
  ]));
  assert.deepEqual(table.rows, [
    ['Q1', '120'],
    ['Q1', '130'],
  ]);
});

test('HTML extraction keeps row-heading tables as data rows', () => {
  const table = tables.extractHtmlTable(fakeTable([
    [fakeCell('Revenue', { tag: 'th' }), fakeCell('120')],
    [fakeCell('Cost', { tag: 'th' }), fakeCell('80')],
  ]));
  assert.deepEqual(table.header, ['Column 1', 'Column 2']);
  assert.deepEqual(table.rows, [
    ['Revenue', '120'],
    ['Cost', '80'],
  ]);
});

test('HTML extraction ignores blank rows inside multi-row headers', () => {
  const table = tables.extractHtmlTable(fakeTable([
    [fakeCell('Metric', { tag: 'th' }), fakeCell('2024', { tag: 'th' })],
    [fakeCell('', { tag: 'th' }), fakeCell('', { tag: 'th' })],
    [fakeCell('', { tag: 'th' }), fakeCell('max', { tag: 'th' })],
    [fakeCell('Revenue'), fakeCell('150')],
  ]));
  assert.deepEqual(table.header, ['Metric', '2024 / max']);
  assert.deepEqual(table.rows, [['Revenue', '150']]);
});

test('HTML extraction keeps mixed blank-td second header rows out of data', () => {
  const table = tables.extractHtmlTable(fakeTable([
    [fakeCell('Metric', { tag: 'th' }), fakeCell('2024', { tag: 'th' })],
    [fakeCell(''), fakeCell('max', { tag: 'th' })],
    [fakeCell('Revenue'), fakeCell('150')],
  ], 2));
  assert.deepEqual(table.header, ['Metric', '2024 / max']);
  assert.deepEqual(table.rows, [['Revenue', '150']]);
});

test('HTML extraction keeps ambiguous blank rows as data outside thead', () => {
  const table = tables.extractHtmlTable(fakeTable([
    [fakeCell('Metric', { tag: 'th' }), fakeCell('2024', { tag: 'th' })],
    [fakeCell(''), fakeCell('Revenue', { tag: 'th' })],
    [fakeCell(''), fakeCell('Cost', { tag: 'th' })],
  ]));
  assert.deepEqual(table.header, ['Metric', '2024']);
  assert.deepEqual(table.rows, [
    ['', 'Revenue'],
    ['', 'Cost'],
  ]);
});

test('HTML extraction respects scope-col subheaders outside thead', () => {
  const table = tables.extractHtmlTable(fakeTable([
    [fakeCell('Metric', { tag: 'th' }), fakeCell('2024', { tag: 'th' })],
    [fakeCell(''), fakeCell('max', { tag: 'th', scope: 'col' })],
    [fakeCell('Revenue'), fakeCell('150')],
  ]));
  assert.deepEqual(table.header, ['Metric', '2024 / max']);
  assert.deepEqual(table.rows, [['Revenue', '150']]);
});

test('HTML extraction keeps mixed scoped rows as data rows', () => {
  const table = tables.extractHtmlTable(fakeTable([
    [fakeCell('Revenue', { tag: 'th', scope: 'col' }), fakeCell('120')],
    [fakeCell('Cost', { tag: 'th', scope: 'row' }), fakeCell('80')],
  ]));
  assert.deepEqual(table.header, ['Column 1', 'Column 2']);
  assert.deepEqual(table.rows, [
    ['Revenue', '120'],
    ['Cost', '80'],
  ]);
});

test('HTML extraction respects explicit thead labels before row headings', () => {
  const table = tables.extractHtmlTable(fakeTable([
    [fakeCell('Metric'), fakeCell('2024')],
    [fakeCell('Revenue', { tag: 'th' }), fakeCell('150')],
    [fakeCell('Cost', { tag: 'th' }), fakeCell('92')],
  ], 1));
  assert.deepEqual(table.header, ['Metric', '2024']);
  assert.deepEqual(table.rows, [
    ['Revenue', '150'],
    ['Cost', '92'],
  ]);
});
