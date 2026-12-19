const assert = require('node:assert/strict');
const fs = require('node:fs');
const {JSDOM} = require('jsdom');
const read = path => fs.readFileSync('frontend/' + path,'utf8');
const {window:w} = new JSDOM(read('landing.html'),{runScripts:'outside-only',url:'https://example.test/'});
const d = w.document;
assert.equal(d.querySelectorAll('.module-card').length,6);
assert.equal(d.querySelectorAll('.module-card')[4].id,'cardWaScheduler');
assert(!d.querySelector('#cardSakha'));
assert(!/waSchedules|wa-scheduler.js/i.test(read('mis.html')));
const script = [...d.scripts].find(s=>s.textContent.includes('function updateUI')).textContent;
const functions = ['updateUI','setCardAccess','openModule','escapeHtml'].map(name=>{
    const start=script.indexOf('function '+name+'(');
    assert(start>=0);
    return script.slice(start,script.indexOf('\n    function ',start+10));
});
w.$ = id=>d.getElementById(id);
w.eval(functions.join('\n').replace('window.location.href = url;', 'window.visited = url;'));
assert.match(read('wa-scheduler.html'),/static\/wa-scheduler\.js/);
w.eval(read('static/wa-scheduler.js'));
w.HTMLDialogElement.prototype.showModal=function(){this.open=true};
w.HTMLDialogElement.prototype.close=function(){this.onclose()};
let calls=0;
w.api=async(method,path)=>{
    assert.equal(method,'GET');
    assert.equal(path,'/wa-scheduler');
    calls++;
    return [{account:'Sample',accountId:1,group:'Team',files:['report.xlsx'],state:'ready',sent:0}];
};
w.alert=()=>{};
(async()=>{
    for(const role of [null,'user','admin','superadmin']){
        w.updateUI(role && {role,access_sakha:true});
        const allowed=['admin','superadmin'].includes(role);
        assert.equal(w.$('statusWaScheduler').textContent,allowed?'Open':'Locked');
        w.visited = null;
        await w.openModule('/wa-scheduler');
        assert.equal(w.visited,allowed?'/wa-scheduler':null);
        if(allowed){
            await w.openWaSchedules();
            assert.match(w.$('waQueue').textContent,/Sample · Team/);
            d.querySelector('[data-close]').click();
            assert(!w.$('waQueue'));
        }
    }
    assert.equal(calls,2);
    console.log('Dashboard scheduler checks passed');
})().catch(e=>{console.error(e);process.exitCode=1});
