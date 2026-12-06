const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const html = fs.readFileSync(path.join(__dirname, '../frontend/mini_robos.html'), 'utf8');
const script = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].at(-1)[1];
const nodes = new Map();
function element() {
    return {
        children: [], attributes: {}, hidden: false,
        append(...children) { this.children.push(...children); },
        replaceChildren(...children) { this.children = children; },
        setAttribute(name, value) { this.attributes[name] = value; },
        getAttribute(name) { return this.attributes[name]; },
        addEventListener(name, callback) { this[name] = callback; },
        set id(value) { this.elementId = value; nodes.set(value, this); },
        get id() { return this.elementId; },
        querySelectorAll() { return this.children.map(group => group.children[0]); },
    };
}
nodes.set('statuses', element());
const context = vm.createContext({
    document: { getElementById: id => nodes.get(id), createElement: element, createTextNode: text => text },
    location: { pathname: '/mini-robos', hash: '' },
    localStorage: { getItem: () => '[]', setItem() {} },
});
const frontend = new vm.Script(script.slice(0, script.indexOf('function home()')));
frontend.runInContext(context);
assert.equal(typeof context.groupAgents, 'function', 'The Auto Agents list groups agents by account');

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
assert.deepEqual(Array.from(groups[1].counts, pair => Array.from(pair)), [['missed', 1], ['on_track', 1]]);
assert.deepEqual(Array.from(groups[2].counts, pair => Array.from(pair)), [['on_track', 1]]);
assert.equal(context.groupAgents([]).length, 0);
const projectGroups = context.groupAgents([
    {account_id: 11, client: 'DSU', slug: 'dsu-first', status: 'on_track'},
    {account_id: 11, client: 'DSU', slug: 'dsu-second', status: 'on_track'},
], [{id: 11, name: 'DSU'}, {id: 12, name: 'DSI'}]);
assert.deepEqual(Array.from(projectGroups, group => [group.name, group.counts.size, group.rows.length]),
    [['DSI', 0, 0], ['DSU', 1, 2]]);
const special = context.groupAgents([
    {account_id: null, slug: 'unassigned', status: 'on_track'},
    {account_id: 5, client: 'The Little Gym (TLG)', slug: 'tlg-lead-routing', status: 'on_track'},
    {account_id: null, slug: 'tlg-whitefield-script', status: 'on_track'},
    {account_id: null, slug: 'sakha-reporting-sync', status: 'on_track'},
]);
assert.deepEqual(Array.from(special, group => [group.name, group.rows.length]),
    [['Sakha', 1], ['TLG', 2], ['Other (admin only)', 1]]);

vm.runInContext(`
    agents = [{account_id: 1, client: 'Alpha', name: 'First robo', slug: 'first', status: 'on_track', slots: []}];
    listing = el('div');
    listing.id = 'test-list';
    filters = Object.fromEntries(['search', 'client', 'type', 'source'].map(key => [key, {value: ''}]));
    renderList();
`, context);
const statusButtons = nodes.get('statuses').children;
assert.deepEqual(statusButtons.map(control => control.children.map(child => child.textContent)),
    [['All', '1'], ['Failing', '0'], ['Missed', '0'], ['Late', '0'],
     ['No signal', '0'], ['Paused', '0'], ['On track', '1']]);
assert.equal(statusButtons[0].getAttribute('aria-pressed'), 'true');
const group = () => nodes.get('test-list').children[0];
const expanded = () => group().children[0].getAttribute('aria-expanded');
assert.equal(expanded(), 'false', 'A fresh page ignores the old expanded preference');
assert.equal(group().children[1].hidden, true);
const columns = group().children[0].children;
assert.equal(columns[0].children[1].textContent, 'Alpha');
assert.equal(columns[1].textContent, '1');
assert.equal(columns[2].children[0].textContent, '1 on track');
assert.equal(columns[2].children[0].className, 'account-status on_track');
group().children[0].click();
context.renderList();
assert.equal(expanded(), 'true', 'A refresh of the list keeps the current page state');
context.setAllAccounts(false);
assert.equal(expanded(), 'false');
vm.runInContext("filters.search.value = 'first'; renderList()", context);
assert.equal(expanded(), 'true');
vm.runInContext("filters.search.value = ''; renderList()", context);
assert.equal(expanded(), 'false');
context.setAllAccounts(true);
assert.equal(expanded(), 'true');
vm.runInContext("agents = []; projects = [{id: 12, name: 'DSI'}]; renderList()", context);
assert.equal(group().children[0].children[0].children[1].textContent, 'DSI');
assert.equal(group().children[0].children[1].textContent, '0');
assert.equal(group().children[1].children[0].textContent, 'No agents yet.');
context.setAllAccounts(true);
context.renderList();
assert.equal(expanded(), 'true', 'Expand all includes empty projects after a refresh');
vm.runInContext("selectedStatus = 'failing'; renderList()", context);
assert.equal(group().textContent, 'No agents match these filters.');
console.log('Auto Agents grouping, summaries, collapsed default, search, and toggles passed.');
