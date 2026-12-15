const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const src = fs.readFileSync(path.join(__dirname,'../frontend/static/dsu-intelligence.js'),'utf8');
const assess = new Function(src+'\nreturn dsuEvidence;')();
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
