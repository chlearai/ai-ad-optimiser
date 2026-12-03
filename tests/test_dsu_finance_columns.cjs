const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { join } = require('node:path');
const { test } = require('node:test');

const html = readFileSync(join(__dirname, '../frontend/mis.html'), 'utf8');
const start = html.indexOf('    function dsuFinanceSpendPeriod(');
const end = html.indexOf('    function dsuAddBudgetEntry()', start);
const createRenderers = new Function('$', 'escapeHtml', 'dsuTabBar', 'DSU_REPORT_INCEPTION',
    html.slice(start, end) + '\nreturn { buildDSUTable5, buildDSUTable7 };');

const reportRange = { spend_start: '2026-12-02', spend_end: '2026-12-02' };
const clean = cell => cell.replace(/<[^>]+>/g, '').trim();
const total = (budget, spend) => ({ course: 'Total', budget, spend, remaining: budget - spend });

function reportRows(markup) {
    const body = markup.match(/<tbody>([\s\S]*?)<\/tbody>/)[1];
    return Array.from(body.matchAll(/<tr\b[^>]*>([\s\S]*?)<\/tr>/g), row =>
        Array.from(row[1].matchAll(/<td\b[^>]*>([\s\S]*?)<\/td>/g), cell => clean(cell[1])));
}

test('budget aligns spend and remaining when both campuses have zero budget', () => {
    const element = {};
    const { buildDSUTable5 } = createRenderers(() => element, String, () => '', '2026-12-02');
    buildDSUTable5({
        ...reportRange,
        campus4_rows: [{ course: 'B.Tech', status: '—', spend: 0 }],
        campus3_rows: [{ course: 'BBA', status: '—', spend: 0 }, { course: 'B Com', status: 'Live', spend: 114 }],
        campus4_total: total(0, 0),
        campus3_total: total(0, 114),
        grand_total: { ...total(0, 114), course: 'GRAND TOTAL' },
    });

    const rows = reportRows(element.innerHTML);
    assert.deepEqual(rows[1], ['B.Tech', '—', '', '₹0', '']);
    assert.deepEqual(rows[4], ['BBA', '—', '', '₹0', '']);
    assert.deepEqual(rows[5], ['B Com', 'Live', '', '₹114', '']);
    assert.deepEqual(rows[6], ['Total', '', '₹0', '₹114', '₹-114']);
    assert.deepEqual(rows[7], ['GRAND TOTAL', '', '₹0', '₹114', '₹-114']);
});

test('monthly summary shows the same spend under Google Spend and the deficit under Available Balance', () => {
    const element = {};
    const { buildDSUTable7 } = createRenderers(() => element, String, () => '', '2026-12-02');
    const totals = { amount: 0, google_spend: 114, meta_spend: 0, total_spend: 114, available_balance: -114 };
    buildDSUTable7({
        ...reportRange,
        rows: [{ ...totals, date: '2026-12-02', received_monthly: 0, is_virtual: true, is_first_in_month: true }],
        grand_total: totals,
    });

    const [month, grandTotal] = reportRows(element.innerHTML);
    assert.deepEqual(month, ['02-Dec-2026', '₹0', '₹0', '-', '-', '₹114', '₹0', '₹114', '₹-114', '']);
    assert.deepEqual(grandTotal, ['GRAND TOTAL', '₹0', '₹0', '', '', '₹114', '₹0', '₹114', '₹-114', '']);
    assert.match(element.innerHTML, /Google spend for 2 Dec 2026/);
});
