const {JSDOM}=require('jsdom');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const html=fs.readFileSync('frontend/wa-scheduler.html','utf8');
const js=fs.readFileSync('frontend/static/wa-dsu.js','utf8');
const state={
  client:'DSU',owner:'Owner <script>',now:'2026-12-21T08:40:00+05:30',storage:true,
  enabled:false,configured:false,paused:false,trend:Array(14).fill(0),messages:[],history:[],
  settings:{start:'2026-12-04',through:'2026-12-31',source:'DSU',holidays:['2026-12-25','2026-12-26'],takeover:[],revision:1},
  calendar:Array.from({length:14},(_,i)=>({date:new Date(Date.UTC(2026,11,21+i)).toISOString().slice(0,10),active:i%7!==6,reason:i%7===6?'Sunday':'Working day'})),
  runs:[{kind:'performance',id:'2026-12-21-performance',state:'ready',files:['daily.png'],metrics:{},review:[],version:'a'},
    {kind:'exceptions',id:'2026-12-21-exceptions',state:'held',files:['exceptions.png'],version:'b',metrics:{},review:[{course:'B.Tech',reason:'Missing recording',ref:'ref'}]}]
};
const {window:w}=new JSDOM(html,{url:'https://example.test/wa-scheduler',runScripts:'outside-only'});
const doc=w.document;
w.localStorage.setItem('adoptima_token','test');
w.scrollTo=()=>{};
w.HTMLDialogElement.prototype.showModal=function(){this.open=true};
w.HTMLDialogElement.prototype.close=function(){this.open=false};
const tick=()=>new Promise(done=>setImmediate(done));
let calls=[],finish;
w.fetch=async(url,opts)=>{
  assert(url.startsWith('/api/wa-scheduler/dsu'));
  assert.equal(opts.headers.Authorization,'Bearer test');
  const body=JSON.parse(opts.body||'{}');
  calls.push(body);
  if(body.action==='prepare')await new Promise(done=>finish=done);
  if(body.action==='pause')state.paused=true;
  if(body.action==='approve'){
    assert.equal(body.kind,'exceptions');assert.equal(body.version,'b');
    state.runs[1].state='ready';
  }
  const answer={text:'DSU schedule verified',action:'calendar'};
  if(url.endsWith('/ask'))state.messages.unshift({channel:'owner',question:body.text,...answer});
  return {ok:true,status:200,json:async()=>structuredClone(url.endsWith('/ask')?answer:state)};
};
const click=async key=>{
  const area=doc.querySelector('dialog[open]')||doc;
  const b=area.querySelector('[data-do="'+key+'"]');
  assert(b,'Missing '+key+' in '+(area.textContent||doc.body.textContent).slice(0,190));
  b.click();await tick();
};
(async()=>{
  w.eval(js);await tick();
  assert(doc.querySelector('.app.b'));
  assert(!doc.querySelector('#views script'));
  assert.match(doc.querySelector('#views').textContent,/Sending off|Sender setup|Not connected/);
  await click('assistant');
  assert(doc.querySelector('.app.c'));
  await click('askQueue');
  assert.match(doc.querySelector('#views').textContent,/DSU schedule verified/);
  await click('exc');await click('approve');
  assert.equal(state.runs[1].state,'ready');
  if(doc.querySelector('dialog[open]'))await click('close');
  await click('home');await click('new');
  assert.equal(doc.querySelector('#calendarForm textarea').value,'2026-12-25\n2026-12-26');
  await click('close');await click('perf');await click('prepare');
  assert(!doc.querySelector('dialog[open]'));
  await click('pause');await click('confirmPause');
  assert(state.paused);
  finish();await tick();
  assert(!calls.some(c=>c.action==='send'));
  w.close();
  console.log('PASS DSU overview, owner state, assistant, scoped decision, pause and no live dispatch');
})().catch(e=>{w.close();console.error(e);process.exitCode=1});
