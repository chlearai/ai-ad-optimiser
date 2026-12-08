const fs = require('fs'), assert = require('node:assert/strict');
const {JSDOM} = require(require.resolve('jsdom', {paths:[process.env.MIS_NODE_MODULE_ROOT || '../Centralized - MIS/frontend']}));
const dom = new JSDOM(fs.readFileSync('frontend/mis.html','utf8'), {url:'https://example.test/insightdesk',runScripts:'outside-only'});
const w = dom.window;
w.setTimeout = () => 0;
for (const script of w.document.querySelectorAll('script:not([src])')) {
    w.eval(script.textContent.replaceAll("'DOMContentLoaded'", "'test-init'") + (script.textContent.includes('const API =') ? '\nwindow.setTestAccounts = rows => {allAccounts=rows;renderAccountList();};' : ''));
}
const requests = [];
let data={rows:[{date:'2026-11-21',inbound:0,outbound:9,leads:29,checked_at:'2026-11-22T06:00:00Z'}],totals:{inbound:0,outbound:9,leads:29},through:'2026-11-21',complete:true,verified_through:'2026-11-21',can_update:true};
let ageing = {
    status: 'live', as_of: '2026-12-07T04:00:00Z',
    buckets: ['0–1 days', '2–5 days', '6–10 days', '11–15 days', 'More than 15 days'],
    rows: [{stage:'New Enquiry', counts:[6,5,0,0,0], total:11}],
    totals: {counts:[6,5,0,0,0], total:11}
};
w.fetch=async (url,opts)=>{
    requests.push({url,opts});
    return {ok:true,json:async()=>url.endsWith('/lead-ageing') ? ageing : data};
};
(async()=>{
    w.setTestAccounts([{id:42,name:'Mantri Webcity'}]);
    await w.selectAccount(42);
    assert.equal(w.document.querySelectorAll('#reportContent table').length,2);
    assert.equal(w.document.querySelectorAll('#mantriDailyMis tbody tr').length,1);
    const ageingHost = w.document.getElementById('webcityLeadAgeing');
    assert.match(ageingHost.textContent, /Test leads excluded/);
    assert.equal(ageingHost.querySelector('thead th:last-child').textContent, 'Total');
    assert.equal(ageingHost.querySelector('tfoot th').textContent, 'Total CRM People');
    assert.equal(ageingHost.querySelector('tfoot td:last-child').textContent, '11');
    assert.match(ageingHost.querySelector('.ageing-summary').textContent, /11 CRM People/);
    assert.match(ageingHost.querySelector('.ageing-summary').textContent, /0 of 11 New Enquiries/);
    ageing = {...ageing, rows:[{stage:'New Enquiry', counts:[6,5,4,0,0], total:15}],
              totals:{counts:[6,5,4,0,0],total:15}};
    await w.renderMantriWebcityLeadAgeing(42);
    assert.match(ageingHost.querySelector('.ageing-summary').textContent, /15 CRM People/);
    assert.match(ageingHost.querySelector('.ageing-summary').textContent, /4 of 15 New Enquiries/);
    ageing = {...ageing, status:'stale'};
    await w.renderMantriWebcityLeadAgeing(42);
    assert.match(ageingHost.querySelector('[role=status]').textContent, /Sync delayed/);
    ageing = {status:'unavailable', message:'Waiting for the first successful Sakhaa sync.'};
    await w.renderMantriWebcityLeadAgeing(42);
    assert.equal(ageingHost.querySelector('tfoot'), null);
    assert.match(ageingHost.querySelector('[role=status]').textContent, /Waiting for/);
    assert(!w.document.getElementById('reportContent').textContent.includes('Executive Summary'));
    assert(!requests.some(r=>r.url.includes('crm-summary')));
    assert.match(w.document.getElementById('reportContent').textContent,/21-11-2026/);
    assert.match(w.document.getElementById('mantriCoverage').textContent, /Calls verified through/);
    assert.equal(w.document.getElementById('mantriFrom').type,'date');
    assert.equal(w.document.getElementById('mantriTo').type,'date');
    assert.equal(w.document.querySelectorAll('#mantriExcel').length,1);
    assert.equal(w.document.querySelectorAll('#mantriRefreshCounts').length,1);
    await w.renderMantriWebcityLeadAgeing(42, true);
    assert.equal(requests.at(-2).opts.method, 'POST');
    assert.match(requests.at(-2).url, /\/42\/refresh-crm$/);
    await w.refreshMantriWebcityCounts(42);
    assert(requests.some(r => r.opts.method === 'POST' && r.url.endsWith('/42/refresh-crm')));
    w.document.getElementById('mantriFrom').value='2026-11-21';
    w.document.getElementById('mantriTo').value='2026-11-19';
    await w.applyMantriRange({preventDefault(){}},42);
    assert.match(w.document.getElementById('mantriRangeError').textContent,/From date/);
    w.document.getElementById('mantriFrom').value='2026-11-19';
    w.document.getElementById('mantriTo').value='2026-11-21';
    await w.applyMantriRange({preventDefault(){}},42);
    assert.match(requests.filter(r=>r.url.includes('/daily-counts')).at(-1).url,/start=2026-11-19&end=2026-11-21/);
    data={...data,rows:[{date:'2026-11-22',inbound:null,outbound:null,leads:null,checked_at:null}],totals:{inbound:null,outbound:null,leads:null},complete:false,pending_days:1,through:'2026-11-22',can_update:false};
    await w.renderMantriWebcityCounts({id:42});
    assert.equal(w.document.querySelectorAll('#mantriCountsForm').length,0);
    assert.match(w.document.getElementById('mantriCoverage').textContent, /Call verification pending for 1 day/);
    assert.equal(w.document.querySelector('#mantriDailyMis tbody tr').textContent.includes('—'),true);
    console.log('Mantri UI: exclusive routing, four columns, counts, missing-day state and admin-only editor passed');
})().catch(e=>{console.error(e);process.exitCode=1;});
