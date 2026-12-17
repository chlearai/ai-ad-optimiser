const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const src = fs.readFileSync(path.join(__dirname,'../frontend/static/dsu-intelligence.js'),'utf8');
const assess = new Function(src+'\nreturn dsuEvidence;')();
const fields = new Function(src+'\nreturn dsuClientFields;')();
{
  const asOf=Date.parse('2026-12-17T09:00:00Z');
  const record=assess({complete:true,created:'2026-12-14T20:00:00Z',submitted:true,
    submittedDate:'2026-12-16',events:[
      {kind:'Inbound',status:'Missed',at:'2026-12-17T08:45:00Z'},
      {kind:'Feedback',status:'No Answer',at:'2026-12-17T08:31:00Z'},
      {kind:'Outbound',status:'Answered',seconds:24,at:'2026-12-17T08:30:00Z'},
      {kind:'Inbound',status:'Missed',at:'2026-12-17T08:00:00Z'}
    ]},asOf);
  const read=layout=>fields(record,layout,asOf,t=>t?new Date(t).toISOString():'',ms=>ms/60000+' min');
  assert.equal(read('application').days,1);
  assert.equal(read('audit-waiting').elapsed,'15 min');
  assert.equal(read('audit-delayed').wait,'30 min');
  assert.equal(read('audit-mismatch').callStatus,'Answered');
  assert.equal(read('audit-short').duration,'00:00:24');
  assert.equal(read('audit-missed').callback,'No callback recorded\n2026-12-17T08:30:00.000Z');
}
const charts = new Function(src+'\nreturn dsuCharts;')();
const sample = [
  {source:'Meta',junk:true,latest:{reason:'By Mistake Enquired'},complete:true,outbound:[],mature:true},
  {source:'Google',submitted:true,program:'BCA',complete:false,outbound:[]}
];
assert.deepEqual(charts(sample).map(chart=>chart.total),[2,2,2,1,2,1]);
for(const chart of charts(sample)){
  for(const part of chart.parts){
    assert.equal(part.value,sample.filter(r=>chart.read(r)===part.label).length);
  }
}
const now=Date.parse('2026-12-16T10:00:00Z');
const row={stage:'Junk',created:'2026-12-14T10:00:00Z',complete:true,events:[
  {kind:'Feedback',at:'2026-12-14T11:00:00Z',outcome:'Connected',follow:'2026-12-15T09:00:00Z'}
]};
assert.equal(assess(row,now).connected,false);
assert.equal(assess(row,now).overdue,true);
assert.equal(assess(row,now).review,true);
assert.equal(assess(row,now).timely,false);
assert.equal(assess({...row,complete:false},now).eligible,false);
assert.equal(assess(row,now-86400001).eligible,false);
row.events.push({kind:'Outbound',status:'Answered',at:'2026-12-15T10:00:00Z'});
assert.equal(assess(row,now).timely,true);
assert.equal(assess(row,now).overdue,false);
assert.equal(assess(row,now).connected,true);
row.events[1].at='2026-12-15T10:00:01Z';
assert.equal(assess(row,now).timely,false);
console.log('DSU call timing and feedback checks passed');
const missed = {kind:'Inbound',status:'Missed',at:'2026-12-14T10:20:00Z'};
const call = {kind:'Outbound',status:'Answered',seconds:18,at:'2026-12-14T11:00:00Z'};
const feedback = {kind:'Feedback',status:'Ringing No Answer',at:'2026-12-14T11:01:00Z'};
const stage = {kind:'Stage',status:'Application Expected',outcome:'Junk',at:'2026-12-14T11:02:00Z'};
const related = assess({...row,events:[stage,feedback,call,missed]},now);
assert.equal(related.callbacks[0].wait,40*60000);
assert.ok(related.callbacks[0].late && !related.callbacks[0].pending);
assert.equal(related.short.length,1);
assert.ok(related.mismatch && related.interested && !related.unsupported);
assert.equal(related.conflicts.size,1);
const closed = assess({...row,events:[stage,missed]},now);
assert.ok(closed.unsupported && closed.callbacks[0].pending);
assert.equal(assess({...row,complete:false,events:[stage]},now).unsupported,false);
assert.equal(assess({...row,events:[{...call,at:'2026-12-14T12:00:00Z'},stage]},now).unsupported,true);
const lost=assess({...row,events:[{...feedback,reason:'Parents/Guardian did not Agree'},
    {kind:'Transcript',note:'Example'},call]},now);
assert.ok(lost.parent && lost.transcripts.length===1);
assert.equal(assess({...row,events:[{kind:'Quality',note:'Example'}]},now).hasNotes,false);
console.log('DSU disposition, callback, duration and NCX checks passed');
const exportCsv = new Function(src+'\nreturn dsuContactCsv;')();
const csv = exportCsv('By Mistake Enquired', [
    {name:'Lee, "Test"',email:'test@example.org',mobile:'00123'},
    {name:'=1+2',email:null,mobile:'+919999999999'}
]);
assert.ok(csv.startsWith('\uFEFF'));
assert.equal(csv.split('\r\n').length,3);
assert.ok(csv.includes('"Lee, ""Test"""'));
assert.ok(csv.includes("'=1+2") && csv.includes("'+919999999999"));
assert.ok(csv.includes('test@example.org') && csv.includes('By Mistake Enquired'));
