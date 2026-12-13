const fs=require('fs'), assert=require('node:assert/strict');
const {JSDOM}=require(require.resolve('jsdom',{paths:[process.env.MIS_NODE_MODULE_ROOT]}));
const dom=new JSDOM(fs.readFileSync('frontend/mis.html','utf8'),{url:'https://example.test/insightdesk',runScripts:'outside-only'});
const w=dom.window;
w.setTimeout=()=>0;
for(const script of w.document.querySelectorAll('script:not([src])')) {
    w.eval(script.textContent.replaceAll("'DOMContentLoaded'","'test-init'")+(script.textContent.includes('const API =') ? '\nwindow.setTestAccounts = rows => {allAccounts=rows;renderAccountList();};' : ''));
}
w.webcityAdsDates=()=>({today:'2026-12-05',yesterday:'2026-12-04'});
const row={project:'Webcity',leads:2,cpl:581.5,google_spend:null,meta_spend:1163,total_spend:1163};
const section={start:'2026-12-04',end:'2026-12-04',rows:[row],total:{...row,project:'TOTAL'}};
let payload={daily:section,cumulative:section,status:'live',source:{name:'Webcity',id:'act_123'},generated_at:'2026-12-05T10:00:00Z'};
const counts={start:'2026-11-21',end:'2026-11-21',through:'2026-12-04',rows:[{date:'2026-11-21',inbound:0,outbound:9,leads:29}],totals:{inbound:0,outbound:9,leads:29},complete:true,can_update:false};
const requests=[];
w.fetch=async(url,opts)=>{requests.push(url);return {ok:true,json:async()=>url.includes('/performance')?payload:counts};};
(async()=>{
    w.setTestAccounts([{id:42,name:'Mantri Webcity'}]);
    await w.selectAccount(42);
    const tabs = [...w.document.querySelectorAll('#webcityReports button')];
    assert.equal(tabs.length,7);
    assert.equal(tabs[6].textContent,'Sheet Status');
    assert.equal(tabs[0].getAttribute('aria-pressed'),'true');
    const initialRequests = requests.length;
    tabs.forEach((tab,i) => {
        tab.click();
        const visible = [...w.document.querySelectorAll('#webcityReports ~ section')].filter(el=>!el.hidden);
        assert.deepEqual(visible.map(el=>el.id),[tab.getAttribute('aria-controls')]);
        if(i<2) {
            const panels = [...visible[0].querySelectorAll('.webcity-panel')];
            assert.deepEqual(panels.filter(el=>w.getComputedStyle(el).display!=='none').map(el=>el.querySelector('h3').textContent),[tab.textContent]);
        }
    });
    assert.equal(requests.length,initialRequests+1);
    assert.ok(requests.at(-1).endsWith('/42/sheet-status'));
    tabs[4].click();
    await w.renderMantriWebcityCounts({id:42});
    assert.equal(w.document.querySelector('#webcityReports [aria-pressed=true]').textContent,'Calls and CRM Leads');
    w.document.querySelector('#webcityReports button').click();
    const host=w.document.getElementById('webcityAdvertising');
    assert.equal(host.querySelectorAll('table').length,2);
    for (const heading of w.document.querySelectorAll('#webcityAdvertising thead th, #mantriDailyMis thead th')) {
        assert.equal(w.getComputedStyle(heading).backgroundColor, 'rgb(116, 15, 48)');
        assert.equal(w.getComputedStyle(heading).color, 'rgb(255, 255, 255)');
    }
    assert.deepEqual([...host.querySelector('thead').children[0].children].map(c=>c.textContent),['Project','Lead','CPL','Google Spend','Meta Spend','Total Spend ↓']);
    assert.match(host.textContent,/4 December 2026/);
    assert(!host.textContent.includes('Course'));
    assert.equal(host.querySelector('tbody tr').textContent.replace('Webcity',''),host.querySelector('tfoot tr').textContent.replace('TOTAL',''));
    assert.equal(w.document.querySelectorAll('#mantriDailyMis table').length,1);
    assert(!requests.some(r=>r.includes('dsu')||r.includes('crm-summary')));
    await w.setWebcityAdsPreset('daily','today',42);
    assert.match(requests.at(-1),/daily_start=2026-12-05&daily_end=2026-12-05/);
    await w.setWebcityAdsPreset('cumulative','custom',42);
    const form=host.querySelector('section[aria-label="Cumulative performance"] form');
    form.elements.namedItem('start').value='2026-12-05';
    form.elements.namedItem('end').value='2026-12-04';
    const before=requests.length;
    await w.applyWebcityAdsRange({preventDefault(){},currentTarget:form},'cumulative',42);
    assert.equal(requests.length,before);
    assert.match(w.document.getElementById('webcityAdsError').textContent,/From on or before To/);
    form.elements.namedItem('start').value='2026-12-04';
    await w.applyWebcityAdsRange({preventDefault(){},currentTarget:form},'cumulative',42);
    assert.match(requests.at(-1),/cumulative_start=2026-12-04&cumulative_end=2026-12-04/);
    const unknown={...row,leads:null,cpl:null,meta_spend:null,total_spend:null};
    payload={...payload,status:'unavailable',message:'Reconnect Meta',daily:{...section,rows:[unknown],total:{...unknown,project:'TOTAL'}},cumulative:{...section,rows:[unknown],total:{...unknown,project:'TOTAL'}}};
    await w.renderMantriWebcityPerformance(42);
    assert.match(host.textContent,/Reconnect Meta/);
    assert.equal(host.querySelector('tbody td').textContent,'—');
    let finish;
    w.fetch=()=>new Promise(resolve=>finish=resolve);
    const pending=w.renderMantriWebcityPerformance(42);
    w.goHome();
    finish({ok:true,json:async()=>payload});
    await pending;
    assert.equal(w.document.getElementById('reportContent').textContent,'');
    console.log('Webcity UI passed: layout, totals, Meta-only source, date controls, errors and stale-response protection');
})().catch(error=>{console.error(error);process.exitCode=1;});
