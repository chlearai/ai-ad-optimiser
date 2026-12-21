const fs=require('fs'),path=require('path');
const assess=Function(fs.readFileSync(path.join(__dirname,'../../frontend/static/dsu-intelligence.js'),'utf8')+';return dsuEvidence')();
const data=JSON.parse(fs.readFileSync(0,'utf8')),now=Date.parse(data.asOf);
const out={late:[],review:[]};
const at=e=>Date.parse(e.at),fmt=e=>new Date(at(e)).toLocaleString('en-GB',{timeZone:'Asia/Kolkata',day:'2-digit',month:'short',hour:'2-digit',minute:'2-digit',hourCycle:'h23'});
const answered=e=>/^(answered|connected|successfully connected)$/i.test(e.status);
const unique=a=>[...new Set(a.filter(Boolean))].join('\n')||'Not recorded';
for(const [index,row] of data.leads.entries()){
 const r=assess(row,now),age=now-Date.parse(r.created);
 if(!r.complete||!r.profile||!Number.isFinite(age)||age<0||r.events.some(e=>['Inbound','Outbound','Feedback','Stage'].includes(e.kind)&&!Number.isFinite(at(e))))throw Error('History incomplete');
 if(age>86400000&&!r.outbound.length)out.late.push({index,age});
 const flags=[],logs=[],disps=[],reasons=[],evidence=new Set();
 function flag(key,f,c){
   flags.push(key);
   if(c){evidence.add(c); logs.push(fmt(c)+' · '+c.kind+' · '+(c.status||'Unknown')+(Number.isFinite(c.seconds)?' ('+c.seconds+'s)':''))}
   if(f){disps.push(fmt(f)+' · '+([f.status,f.outcome].filter(Boolean).join(' / ')||r.stage));reasons.push(f.reason)}
 }
 const closure=r.events.find(e=>e.kind==='Stage'&&/^junk\b/i.test(e.outcome));
 const cutoff=closure?at(closure):now;
 const calls=r.calls.filter(e=>at(e)<=cutoff);
 const before=calls.filter(answered);
 const closing=r.feedback.find(e=>/^junk\b/i.test(e.outcome||e.status))||closure||r.latest;
 if(r.junk&&!calls.some(e=>e.kind==='Outbound'))flag('Junk before any outbound attempt',closing,calls[0]);
 if(r.unsupported)flag('Junk without an answered call',closing,calls[0]);
 if(r.junk&&before.length&&!before.some(c=>c.recording)){
   flag('Junk with no recording link on answered calls',closing,before[0]);
   before.forEach(c=>evidence.add(c));
 }
 for(const [f,why] of r.conflicts){
    const label=why==='Answered log with no-answer feedback'?'Call marked answered, feedback says no answer or busy':
        why==='Missed call with a recorded outcome'?'Outcome recorded against an unanswered call':why;
    flag(label,f,r.paired.get(f));
 }
 for(const f of r.feedback){
    if((f.outcome||f.reason)&&!r.outbound.some(c=>at(c)<=at(f))&&!/^junk\b/i.test(f.outcome||f.status)){
       flag('Disposition before first logged outbound attempt',f,r.paired.get(f));
       const first=r.outbound.at(-1);
       logs.push(first?'First outbound later · '+fmt(first)+' · '+first.status:'No outbound attempt logged');
    }
 }
 if(!flags.length)continue;
 const connected=r.calls.filter(answered),linked=[...evidence].filter(c=>c.recording).length;
 out.review.push({index,flags:[...new Set(flags)],attempts:r.outbound.length,connected:connected.length,
 talk:connected.every(c=>Number.isFinite(c.seconds))?connected.reduce((s,c)=>s+c.seconds,0):null,
 status:unique(logs),disposition:unique(disps),reason:unique(reasons),
 recording:evidence.size?'Audio links listed for '+linked+' of '+evidence.size+' flagged calls. Audio not verified.':'No matched call log'});
}
out.late.sort((a,b)=>b.age-a.age);
process.stdout.write(JSON.stringify(out));
