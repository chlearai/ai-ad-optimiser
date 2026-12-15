const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { join } = require('node:path');
const { test } = require('node:test');

const html = readFileSync(join(__dirname, '../frontend/mis.html'), 'utf8');
const start = html.indexOf('    function buildDSUTable4(');
const end = html.indexOf('    function dsuAddBudgetEntry()', start);
const createRenderers = new Function('$', 'escapeHtml', 'dsuTabBar', 'DSU_REPORT_INCEPTION',
    html.slice(start, end) + '\nreturn { buildDSUTable4, buildDSUTable5, buildDSUTable7 };');

const reportRange = { spend_start: '2026-12-02', spend_end: '2026-12-02' };
const clean = cell => cell.replace(/<[^>]+>/g, '').trim();
const total = (budget, spend) => ({ course: 'Total', budget, spend, remaining: budget - spend });

function reportRows(markup) {
    const body = markup.match(/<tbody>([\s\S]*?)<\/tbody>/)[1];
    return Array.from(body.matchAll(/<tr\b[^>]*>([\s\S]*?)<\/tr>/g), row =>
        Array.from(row[1].matchAll(/<td\b[^>]*>([\s\S]*?)<\/td>/g), cell => clean(cell[1])));
}

test('both Course Performance tables put CPL before all spend columns', () => {
    const element = {};
    const first = html.indexOf('    function buildDSUReport(data)');
    const last = html.indexOf('    function buildDSUTable3(data)', first);
    const create = new Function('$', 'escapeHtml', 'dsuTabBar', 'dsuT1Range', 'dsuT2Range',
        't1RangeLabel', 'formatHeaderDate', html.slice(first, last) + '\nreturn buildDSUReport;');
    const range = { preset: 'yesterday', start: '2026-12-03', end: '2026-12-03' };
    const render = create(() => element, String, () => '', { ...range }, { ...range }, String, String);
    const total = { google_leads: 2, meta_leads: 1, leads: 3, cpl: 50, google_spend: 114, meta_spend: 36, spend: 150 };
    const section = { rows: [{ course: 'B.Com', ...total }], total };
    render({ daily: section, cumulative: section });

    const tables = [...element.innerHTML.matchAll(/<table\b[\s\S]*?<\/table>/g)];
    assert.equal(tables.length, 2);
    for (const [table] of tables) {
        assert.match(table, /colspan="8"/);
        assert.equal(table.match(/<th class="text-center">/g).length, 3);
        assert.equal(table.match(/<td class="text-center">/g).length, 6);
        assert.match(table, />Meta Leads<.*>Google Leads<.*>Total Leads<.*>CPL<.*>Google Spend<.*>Meta Spend<.*>Total Spend/s);
        const values = ['1', '2', '3', '₹50', '₹114', '₹36', '₹150'];
        assert.deepEqual(reportRows(table), [['B.Com', ...values], ['TOTAL', ...values]]);
    }
});

test('Applications preserves submissions and shows Meta placeholders separately', () => {
    const element = {};
    const { buildDSUTable4 } = createRenderers(() => element, String, () => '', '2026-12-02');
    const totals = { course: 'Total', submitted: 2, google_submitted: 2, meta_submitted: null, cpa: 57, spend: 114, target: 15 };
    buildDSUTable4({
        ...reportRange, campus4_rows: [], campus3_rows: [{ ...totals, course: 'B.Com' }],
        campus4_total: { course: 'Total', submitted: 0, spend: 0, target: 325 },
        campus3_total: totals, grand_total: { ...totals, course: 'GRAND TOTAL', target: 510 },
    });
    assert.match(element.innerHTML, />Submitted Appls\.<.*>Google Appls\.<.*>Meta Appls\.</s);
    assert.deepEqual(reportRows(element.innerHTML)[3], ['B.Com', '2', '2', '—', '₹57', '₹114', '—', '₹114', '15']);
});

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
    assert.deepEqual(rows[1], ['B.Tech', '—', '—', '₹0', '—', '₹0', '', '']);
    assert.deepEqual(rows[4], ['BBA', '—', '—', '₹0', '—', '₹0', '', '']);
    assert.deepEqual(rows[5], ['B Com', 'Live', '—', '₹114', '—', '₹114', '', '']);
    assert.deepEqual(rows[6], ['Total', '', '—', '₹114', '—', '₹114', '₹0', '₹-114']);
    assert.deepEqual(rows[7], ['GRAND TOTAL', '', '—', '₹114', '—', '₹114', '₹0', '₹-114']);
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
    assert.match(element.innerHTML, /Spend for 2 Dec 2026/);
});
