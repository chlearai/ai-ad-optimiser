const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const html = fs.readFileSync(path.join(__dirname, '../frontend/mini_robos.html'), 'utf8');
const script = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].at(-1)[1];
const context = vm.createContext({
    document: { getElementById() {} },
    location: { pathname: '/mini-robos', hash: '' },
});
const frontend = new vm.Script(script.slice(0, script.indexOf('function renderList()')));
frontend.runInContext(context);
assert.equal(typeof context.groupAgents, 'function', 'The Mini Robos list groups agents by account');

const rows = [
    { account_id: null, client: null, status: 'failing', slug: 'unassigned' },
    { account_id: 2, client: 'Zulu', status: 'missed', slug: 'zulu-missed' },
    { account_id: 3, client: 'Bravo', status: 'late', slug: 'bravo-late' },
    { account_id: 1, client: 'Alpha', status: 'on_track', slug: 'alpha' },
    { account_id: 2, client: 'Zulu', status: 'on_track', slug: 'zulu-good' },
    { account_id: 4, client: 'Zulu', status: 'on_track', slug: 'other-zulu' },
];
const groups = context.groupAgents(rows);
assert.deepEqual(Array.from(groups, group => group.name), ['Bravo', 'Zulu', 'Alpha', 'Zulu', 'Other (admin only)']);
assert.deepEqual(Array.from(groups[1].rows, row => row.slug), ['zulu-missed', 'zulu-good']);
assert.equal(groups[1].summary, '2 robos · 1 on track · 1 missed');
assert.equal(groups[2].summary, '1 robo · 1 on track');
assert.equal(context.groupAgents([]).length, 0);
console.log('Mini Robos grouping, problem-first order, and summaries passed.');
