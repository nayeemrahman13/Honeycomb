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
