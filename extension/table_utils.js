/* Shared structured-table helpers for the reader and Chrome extension. */
(function initHoneycombTables(root, factory) {
  const api = factory();
  root.HoneycombTables = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof self !== 'undefined' ? self : globalThis, function makeHoneycombTables() {
  'use strict';

  const MAX_ROWS = 200;
  const MAX_COLS = 24;
  const MAX_CELL_CHARS = 500;

  function cleanCell(value) {
    return String(value == null ? '' : value)
      .replace(/\s+/g, ' ')
      .trim()
      .slice(0, MAX_CELL_CHARS);
  }

  function normalizeTable(input) {
    if (!input || typeof input !== 'object') return null;
    const header = Array.isArray(input.header) ? input.header.map(cleanCell) : [];
    const rows = (Array.isArray(input.rows) ? input.rows : [])
      .filter(row => Array.isArray(row))
      .map(row => row.map(cleanCell))
      .filter(row => row.some(Boolean))
      .slice(0, MAX_ROWS);
    const width = Math.max(header.length, ...rows.map(row => row.length), 0);
    if (width < 2 || width > MAX_COLS || rows.length < 1 || header.length === 0) return null;
    const pad = row => row.concat(Array(Math.max(0, width - row.length)).fill('')).slice(0, width);
    return {
      title: cleanCell(input.title || '').slice(0, 160),
      header: pad(header),
      rows: rows.map(pad),
    };
  }

  function tableFromRows(rows, title) {
    if (!Array.isArray(rows) || rows.length < 2) return null;
    return normalizeTable({
      title: title || '',
      header: rows[0],
      rows: rows.slice(1),
    });
  }

  function escapeCell(cell) {
    return cleanCell(cell).replace(/\|/g, '\\|');
  }

  function tableToMarkdown(table) {
    const normalized = normalizeTable(table);
    if (!normalized) return '';
    const header = normalized.header.map(escapeCell);
    const lines = [
      '| ' + header.join(' | ') + ' |',
      '| ' + header.map(() => '---').join(' | ') + ' |',
    ];
    normalized.rows.forEach(row => {
      lines.push('| ' + row.map(escapeCell).join(' | ') + ' |');
    });
    return normalized.title ? normalized.title + '\n\n' + lines.join('\n') : lines.join('\n');
  }

  function splitPipeLine(line) {
    let text = String(line || '').trim();
    if (text.startsWith('|')) text = text.slice(1);
    if (text.endsWith('|')) text = text.slice(0, -1);
    return text.split(/(?<!\\)\|/).map(cell => cleanCell(cell.replace(/\\\|/g, '|')));
  }

  function isSeparatorRow(cells) {
    return cells.length >= 2 && cells.every(cell => /^:?-{3,}:?$/.test(cell.trim()));
  }

  function parseMarkdownTable(lines, start) {
    if (start + 2 >= lines.length || !lines[start].includes('|') || !lines[start + 1].includes('|')) return null;
    const header = splitPipeLine(lines[start]);
    const separator = splitPipeLine(lines[start + 1]);
    if (header.length < 2 || separator.length !== header.length || !isSeparatorRow(separator)) return null;
    const rows = [];
    let end = start + 2;
    while (end < lines.length && lines[end].includes('|') && lines[end].trim()) {
      const cells = splitPipeLine(lines[end]);
      if (cells.length !== header.length || isSeparatorRow(cells)) break;
      rows.push(cells);
      end += 1;
    }
    const table = tableFromRows([header].concat(rows));
    return table && rows.length ? { table, end } : null;
  }

  function parseDelimitedRun(lines, start) {
    const rows = [];
    let end = start;
    while (end < lines.length && lines[end].includes('\t') && lines[end].trim()) {
      rows.push(lines[end].split('\t').map(cleanCell));
      end += 1;
    }
    if (rows.length < 2) return null;
    const width = Math.max(...rows.map(row => row.length));
    if (width < 2 || width > MAX_COLS) return null;
    const table = tableFromRows(rows);
    return table ? { table, end } : null;
  }

  function trimBlankLines(text) {
    return text.replace(/^(?:[ \t]*\n)+/, '').replace(/(?:\n[ \t]*)+$/, '');
  }

  function parseTableBlocks(raw) {
    const text = trimBlankLines(String(raw || '').replace(/\r\n?/g, '\n'));
    if (!text) return [];
    const out = [];
    const chunks = text.split(/\n\s*\n+/);
    chunks.forEach(chunk => {
      const lines = chunk.split('\n');
      const prose = [];
      const flushProse = () => {
        const paragraph = prose.join('\n').trim();
        prose.length = 0;
        if (paragraph) out.push(paragraph);
      };
      let i = 0;
      while (i < lines.length) {
        const markdown = parseMarkdownTable(lines, i);
        if (markdown) {
          flushProse();
          out.push({ type: 'table', table: markdown.table });
          i = markdown.end;
          continue;
        }
        if (lines[i].includes('\t')) {
          const delimited = parseDelimitedRun(lines, i);
          if (delimited) {
            flushProse();
            out.push({ type: 'table', table: delimited.table });
            i = delimited.end;
            continue;
          }
        }
        prose.push(lines[i]);
        i += 1;
      }
      flushProse();
    });
    return out;
  }

  function extractHtmlTable(tableEl) {
    if (!tableEl || !tableEl.rows) return null;
    if (tableEl.parentElement && tableEl.parentElement.closest('table')) return null;
    if (tableEl.closest('nav, aside, footer, [role="navigation"], [role="contentinfo"], [role="complementary"], [role="presentation"], .navbox, .vertical-navbox, .authority-control')) {
      return null;
    }
    const sourceRows = Array.from(tableEl.rows).slice(0, MAX_ROWS + 1);
    const rowInfo = sourceRows.map(row => {
      const cells = Array.from(row.cells || []);
      const thCount = cells.filter(cell => cell.localName === 'th').length;
      const explicitHeader = (row.parentElement && row.parentElement.localName === 'thead')
        || Boolean(row.closest && row.closest('thead'));
      const rowHeader = cells.length > 1 && cells[0].localName === 'th' && thCount === 1;
      const hasNonblankDataCell = cells.some(cell => (
        cell.localName === 'td' && cleanCell(cell.innerText || cell.textContent || '')
      ));
      const columnScoped = !hasNonblankDataCell && cells.some(cell => {
        if (cell.localName !== 'th') return false;
        const scope = cell.getAttribute ? cell.getAttribute('scope') : cell.scope;
        return String(scope || '').toLowerCase() === 'col';
      });
      const headerDominated = explicitHeader
        || columnScoped
        || (cells.length > 0 && thCount === cells.length)
        || (!rowHeader && cells.length > 1 && thCount * 2 > cells.length);
      return { cells, thCount, explicitHeader, rowHeader, headerDominated };
    });
    const headerDominated = rowInfo.map(info => info.headerDominated);
    const grid = [];
    sourceRows.forEach((row, rowIndex) => {
      grid[rowIndex] = grid[rowIndex] || [];
      let col = 0;
      Array.from(row.cells || []).forEach(cell => {
        while (grid[rowIndex][col] !== undefined) col += 1;
        const text = cleanCell(cell.innerText || cell.textContent || '');
        const colspan = Math.max(1, Math.min(MAX_COLS, cell.colSpan || 1));
        const rowspan = Math.max(1, Math.min(MAX_ROWS + 1 - rowIndex, cell.rowSpan || 1));
        for (let dr = 0; dr < rowspan; dr += 1) {
          const rr = rowIndex + dr;
          grid[rr] = grid[rr] || [];
          for (let dc = 0; dc < colspan; dc += 1) {
            const cc = col + dc;
            if (cc < MAX_COLS) grid[rr][cc] = (dc === 0 || headerDominated[rowIndex]) ? text : '';
          }
        }
        col += colspan;
      });
    });
    const rowsWithFlags = [];
    grid.forEach((row, rowIndex) => {
      let width = (row || []).length;
      while (width > 0 && !row[width - 1]) width -= 1;
      const values = Array.from({ length: width }, (_, i) => row[i] || '');
      if (values.some(Boolean)) {
        rowsWithFlags.push({ row: values, isHeader: headerDominated[rowIndex] || false });
      }
    });
    const rows = rowsWithFlags.map(entry => entry.row);
    const headerRowCount = rowsWithFlags.reduce((count, entry, index) => (
      index === count && entry.isHeader ? count + 1 : count
    ), 0);
    const title = cleanCell(tableEl.caption ? tableEl.caption.innerText : '');
    const leadingRowHeaderCount = rowInfo.filter(info => info.rowHeader && !info.explicitHeader).length;
    let table = null;
    if (headerRowCount > 1) {
      const width = Math.max(...rows.map(row => row.length), 0);
      const header = Array.from({ length: width }, (_, col) => {
        const parts = [];
        rows.slice(0, headerRowCount).forEach(row => {
          const value = row[col] || '';
          if (value && !parts.includes(value)) parts.push(value);
        });
        return parts.join(' / ');
      });
      table = normalizeTable({ title, header, rows: rows.slice(headerRowCount) });
    } else if (headerRowCount === 0 && leadingRowHeaderCount >= Math.max(2, Math.ceil(rows.length / 2))) {
      const width = Math.max(...rows.map(row => row.length), 0);
      table = normalizeTable({
        title,
        header: Array.from({ length: width }, (_, col) => `Column ${col + 1}`),
        rows,
      });
    } else {
      table = tableFromRows(rows, title);
    }
    if (!table) return null;
    const textLength = table.rows.flat().concat(table.header).join(' ').length;
    if (textLength < 12) return null;
    return table;
  }

  return {
    cleanCell,
    normalizeTable,
    tableFromRows,
    tableToMarkdown,
    parseTableBlocks,
    extractHtmlTable,
  };
});
