'use strict';
const $=id=>document.getElementById(id);
const icons={
view:'M3 4h7v7H3z M14 4h7v7h-7z M3 15h7v6H3z M14 15h7v6h-7z',
compare:'M3 4h18v16H3z M9 4v16M15 4v16',
layers:'m3 7 9-4 9 4-9 4z M3 12l9 4 9-4M3 17l9 4 9-4',
pause:'M8 5v14M16 5v14',play:'M6 3v18l15-9z',bell:'M5 10a7 7 0 0 1 14 0q0 5 2 7H3q2-2 2-7M10 20q2 3 4 0',
add:'M12 4v16M4 12h16',x:'m6 6 12 12M6 18 18 6',check:'m4 12 5 5L20 6',
down:'m6 9 6 6 6-6',next:'m9 6 6 6-6 6',prev:'m15 6-6 6 6 6',right:'M3 12h17m-7-7 7 7-7 7',up:'M12 20V4m-7 7 7-7 7 7',arrow:'M5 19 19 5 M6 5h13v13',
cal:'M6 5h12q3 0 3 3v10q0 3-3 3H6q-3 0-3-3V8q0-3 3-3ZM3 10h18M7 3v4M17 3v4M7 14h1M12 14h1M7 17h1',
clock:'M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0M12 7v5l3 2',
chat:'M20 16a9.5 9.5 0 1 0-16 1L3 21l5-1.1q7 3.2 12-3.9ZM8 11h.2m3.7 0h.2m3.7 0h.2',
report:'M4 20V5q0-2 2-2h9l5 5v11q0 2-2 2H6q-2 0-2-1ZM14 3v6h6M8 17v-2m4 2v-6m4 6v-4',
activity:'M2 12h5l3-9 4 18 3-9h5',chart:'M4 4v16h17M8 16v-5M13 16V5M18 16V8',
alert:'M12 3 3 19q-1 2 1 2h16q2 0 1-2L12 3ZM12 10v4m0 3h.1',
approval:'M8 5H6q-2 0-2 2v12q0 2 2 2h12q2 0 2-2V7q0-2-2-2h-2M9 3h6q1 0 1 1v2q0 1-1 1H9q-1 0-1-1V4q0-1 1-1ZM8 14l3 3 5-6',
auto:'M4 3h5v5H4zM15 16h5v5h-5zM4 16h5v5H4zM6.5 8v8m0-6q0 2 3 2h6q2 0 2 2v2',
spark:'M10 3q.6 9 9 10-8.4 1-9 9-.7-8-8-9 7.3-1 8-10ZM19 2v6M16 5h6',
group:'M14 21v-2q0-5-6-5t-6 5v2M12 7a4 4 0 1 1-8 0 4 4 0 1 1 8 0ZM16 4a4 4 0 0 1 0 7M17 14q5 .7 5 6v1',
plug:'m13 8 5-5M16 11l5-5M11 6l7 7M12 7l-4 4q-3 3 0 6t6 0l4-4M8 17l-5 5',
settings:'M4 4h16M4 12h16M4 20h16 M8 2v4M16 10v4M9 18v4',
log:'M3 11a9 9 0 1 1 2 7M3 5v6h6 M12 7v6l4 2',
send:'M3 3 22 12 3 21l3-9zM6 12h16',
image:'M6 3h12q3 0 3 3v12q0 3-3 3H6q-3 0-3-3V6q0-3 3-3ZM3 18l5-5 3 3 6-7 4 5M10 8a1.6 1.6 0 1 0-3.2 0 1.6 1.6 0 1 0 3.2 0',
sheet:'M6 3h12q3 0 3 3v12q0 3-3 3H6q-3 0-3-3V6q0-3 3-3ZM3 9h18M3 15h18M10 9v12',
clip:'M8 13 16 5a3 3 0 0 1 4 4L9 20a4.6 4.6 0 0 1-6-7L14 2M7 14l-1 1a1.5 1.5 0 0 0 2 2l9-9',
search:'M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0Zm-2 5 6 6',
menu:'M3 5h18M3 12h18M3 19h18',mic:'M9 5a3 3 0 0 1 6 0v7a3 3 0 0 1-6 0ZM5 11v1a7 7 0 0 0 14 0v-1M12 19v3',
sound:'M3 10v4M7 6v12M12 2v20M17 8v8M21 10v4',
shield:'M12 2q3 3 8 4v6q0 6-8 10-8-4-8-10V6q5-1 8-4ZM8 12l3 3 5-6',
tick:'M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0M8 12l3 3 5-6',
sync:'M3 10a9 9 0 0 1 16-4l2 3M21 3v6h-6M21 14a9 9 0 0 1-16 4l-2-3M3 21v-6h6',
help:'M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0M9 9a3 3 0 1 1 5 2l-2 2v1m0 3h.1',
memory:'M5 5q7 0 7 3 0-3 9-3v14q-8 0-9 2-2-2-9-2V5zM12 8v13',
more:'M5 12h.1M12 12h.1M19 12h.1',trend:'M3 17l6-6 4 4 8-9M14 6h7v7',
mark:'M7 19.6 2 21l1.4-5A9.5 9.5 0 1 1 7 19.6ZM12 6v6l4 2',
case:'M12 3 3 7v7q0 5 9 8 9-3 9-8V7zM12 8v5m0 3h.1',mail:'M3 5h18v14H3zM3 5l9 8 9-8',
};

const I=(k,n=17,weight=1.75)=>`<svg width="${n}" height="${n}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="${weight}" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${icons[k]}"/></svg>`;
const tile=(i,colour='',n=19)=>`<span class="tile ${colour}">${I(i,n)}</span>`;
const go=(action,title,cl='',label='')=>`<button type="button" class="${cl}" data-do="${action}" ${label?'title="'+label+'" aria-label="'+label+'"':''}>${title}</button>`;
const ctl=(key,label,icon,extra='')=>go(key,I(icon,18),'ico '+extra,label);
const text=(key,label,icon='right')=>go(key,label+' '+I(icon,14),'link');
const btn=(key,label,icon,primary=false,extra='')=>go(key,(icon?I(icon,16,2):'')+label,(primary?'btn ':'soft ')+extra,label);
const title=(t,link='')=>`<div class="panelhead between"><h2 class="row gap8">${t}</h2>${link}</div>`;
const info=(t,sub)=>`<div><div class="cellname">${t}</div><div class="meta">${sub}</div></div>`;
const head=(t,sub)=>`<div><h3>${t}</h3><div class="hint mt8">${sub}</div></div>`;
const mark=`<span class="logo">${I('mark',23,1.95)}</span>`;
const brand=`<div class="brand">${mark}<span>WA Scheduler</span></div>`;
const fromHash=()=>location.hash==='#assistant'?2:1;
const groups=['CHLEAR-DSU-Reports','DSU | CHLEAR - Official Group'];
const titles=['Performance Reports','Lead Exceptions'];
const days=['Mon','Tue','Wed','Thu','Fri','Sat','Sun'];
const fullDays=['Monday','Tuesday','Wednesday','Thursday','Friday','Saturday','Sunday'];
const views=['Overview','Smart inbox','AI Assistant','Report studio','Scheduler','Automations','Approvals','Tasks','Clients & groups','Analytics','Memory','Connections','Activity log','Settings'];
const glyphs=['view','chat','spark','report','cal','auto','approval','check','group','chart','memory','plug','log','settings'];
const to=['home','inbox','assistant','studio','calendar','auto','review','tasks','groups','analytics','memory','connect','activity','settings'];

const esc=s=>String(s).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;');

const modal=$('modal');
let design=fromHash(),state,period=7,draft='',selected=0,active='',busy=false,timer,localMessages=[];
const format=(d,options)=>new Intl.DateTimeFormat('en-IN',{timeZone:'Asia/Kolkata',...options}).format(new Date(d));
const clock=d=>format(d,{hour:'numeric',minute:'2-digit',hour12:true}).toUpperCase();
const greeting=()=>`Good ${+state.now.slice(11,13)<12?'morning':+state.now.slice(11,13)<17?'afternoon':'evening'}, ${esc(state.owner.split(/[\s@]/)[0])}`;
let datebar,stamp,paused;
const kinds=['performance','exceptions'];
const keys=['perf','exc'];
const run=i=>state.runs.find(r=>r.kind===kinds[i]);
const problem=r=>['held','blocked','uncertain','missed'].includes(r?.state);
const drafts=()=>state.messages.filter(m=>m.state==='draft');
const issues=()=>state.runs.filter(problem);
const count=()=>issues().length?`<span class="counter warn">${issues().length}</span>`:'';
const menu=()=>ctl('menu','Open navigation','menu','mobileonly');
const online=()=>state.enabled&&kinds.every(k=>state.health?.[k]);
const live=()=>go('connect',paused?'Paused':!state.enabled?'Sending off':online()?'Sender verified':'Check sender','sample '+(!paused&&online()?'active':''));
const pause=(s='')=>btn('pause',paused?'Resume':'Pause all',paused?'play':'pause',false,s);
const alarm=()=>ctl('notifications','Notifications','bell',issues().length||drafts().length?'alarm':'');
const add=()=>btn('new','Edit schedule','cal',true);
const dataIcon=i=>i?tile('report','purple'):tile('chart','sky');
const statusName={pending:'Preparing',ready:'Prepared',held:'On hold',uncertain:'Reconcile',accepted:'Accepted',delivered:'Delivered',sending:'Sending',blocked:'Blocked',skipped:'Skipped',rejected:'Rejected',missed:'Missed',expired:'Expired'};
function badge(i,d=0){
 const r=d?null:run(i),day=state.calendar[d],s=r?.state;
 const label=!day.active?day.reason==='Sunday'?'Day off':day.reason==='Working day'?'Scheduled':day.reason==='Calendar not reviewed'?'Set calendar':'Holiday':
 paused&&(!s||s==='ready')?'Paused':statusName[s]||(state.enabled?'Scheduled':'Planned');
 const color=problem(r)?'hold':['accepted','ready','delivered'].includes(s)&&label!=='Paused'?'good':'gray';
 return `<span class="badge ${color}"><span class="dot" style="width:6px;height:6px"></span>${label}</span>`
}
function fileIcons(i){
 const r=run(i);
 return `<div class="row fileicons"><span>${I('image',14)} ${i?'1 image':r?.count?r.count+' images':'Daily & cumulative'}</span>${i?'<span class="xlsx">'+I('sheet',14)+' 3 Excel files</span>':'<span>'+I('report',14)+' Applications</span>'}</div>`
}
function entries(n=60){
 return state.history.slice(0,n).map(l=>go(l.subject.endsWith('performance')?'perf':l.subject.endsWith('exceptions')?'exc':'activity',tile('log','sky',16)+info(esc(l.event),esc(l.subject))+`<time>${clock(l.at*1000)}</time>`,'lineentry')).join('')||'<div class="cardblank">Report checks, approvals and sender updates will appear here.</div>'
}
function groupRow(i){
 return go('group'+i,tile('group',i?'purple':'green',17)+info(groups[i],state.settings.takeover.includes(kinds[i])?'Manual replies':i?'Monitor & draft':'Routine replies only')+`<span class="mar chev">${I('next',15)}</span>`,'lineentry')
}
function navItem(n){return go(to[n],I(glyphs[n],17)+`<span class="lbl">${views[n]}</span>`+(n===6?count():''),'navitem '+(n===(design===2?2:0)?'sel':''),views[n])}
function rail(){
 return `<aside class="rail stack"><a class="brand" href="/" title="Back to Operations Command Center">${mark}<span>WA Scheduler</span></a>
 ${go('groups',`<span class="insignia">D</span><span class="clabel" style="text-align:left"><b>DSU</b><small>Active client</small></span><span class="mar">${I('down',15)}</span>`,'workspace','DSU · Active client')}
 <div class="stack"><span class="eyebrow">Workspace</span>${[0,1,2,3,4,5,6].map(navItem).join('')}</div>
 <div class="stack"><span class="eyebrow">Manage</span>${[8,9,12].map(navItem).join('')}</div>
 <div class="bottomnav stack">${[11,13].map(navItem).join('')}</div>
 ${go('settings',`<span class="avatar">${esc(state.owner.slice(0,2).toUpperCase())}</span><span class="lbl"><b class="text13">${esc(state.owner)}</b><span class="meta" style="display:block">Owner</span></span><span class="mar">${I('more',18,3.3)}</span>`,'owner','Owner settings')}</aside>`
}
function metrics(){
 return `<div class="metrics panel">${[
 ['cal','sky','Deliveries today',state.calendar[0].active?2:0,'calendar'],['layers','green','Files prepared',state.runs.reduce((t,r)=>t+r.files.length,0),'studio'],['chat','purple','Auto-replies',state.trend.at(-1),'inbox'],['approval','orange','Needs review',issues().length,'review']].map(([ico,color,l,num,act])=>go(act,tile(ico,color,20)+`<span class="stack"><small>${l}</small><b>${num}</b></span>`,'metric')).join('')}</div>`
}
function queue(){
 return `<section class="panel due">${title('Today’s deliveries',text('calendar','View schedule'))}${[0,1].map(i=>go(i?'exc':'perf',`<div class="row">${dataIcon(i)}<div>${info(titles[i],groups[i])}${fileIcons(i)}</div></div><div class="data"><time>9:00 AM</time>${badge(i)}</div><span class="chev">${I('next',17)}</span>`,'item drow')).join('')}
 <div class="duefoot">${I('sync',14)} InsightDesk · ${esc(state.calendar[0].reason)} · IST</div></section>`
}

function brief(){
 const r=issues()[0];
 if(r)return [keys[kinds.indexOf(r.kind)],r.state==='held'?'Evidence needed':statusName[r.state],titles[kinds.indexOf(r.kind)],
   esc(r.reason||r.review[0]?.reason||'Review the delivery before continuing.'),'Review evidence'];
 if(!state.storage)return ['connect','Secure storage','Complete setup','Configure encrypted storage before preparing DSU files.','View connections'];
 if(!state.settings.through||state.calendar[0].reason==='Calendar not reviewed')return ['new','Calendar needed','Confirm working days','Review public holidays and DSU closures before scheduling.','Review calendar'];
 if(drafts().length)return ['inbox','Private draft','Review replies','A message needs your decision.','Open inbox'];
 if(!online())return ['connect',state.enabled?'Check sender':'Sending is off','Check the WhatsApp sender','Prepare and inspect reports privately. Sending requires a verified connection and release approval.','View connections'];
 if(paused)return ['pause','Owner controls','Automation paused','Preparation continues while outgoing messages are paused.','Review controls'];
 return ['studio','No pending decisions','DSU reports','Open Report studio to check the latest files.','Open Report studio']
}
function approval(){
 const [key,flag,name,description,action]=brief();
 return `<section class="panel stack">${title('Approval queue '+count(),go('review',I('arrow',18),'muted','Open approvals'))}
 <div class="case"><div class="record row">${I(key==='exc'?'sound':'shield',22)}<div><b>${flag}</b><small>DSU · Owner</small></div></div><h3>${name}</h3><p class="hint">${description}</p>${go(key,action+' '+I('right',16),'btn w100')}</div></section>`
}
function chart(){
 const data=state.trend.slice(-period),scale=Math.ceil(Math.max(3,...data)/3);
 const sum=data.reduce((p,v)=>p+v,0);
 const points=data.map((v,i)=>[i*540/(data.length-1),120-40*v/scale]);
 let line='M'+points[0].join(' ');
 points.slice(1).forEach(([x,y],i)=>{let [a,b]=points[i];line+=`C${a+(x-a)*.48} ${b} ${x-(x-a)*.48} ${y} ${x} ${y}`});
 const labels=Array.from({length:7},(_,i)=>{const d=new Date(state.now);d.setTime(d.getTime()-(6-i)*(period===7?1:2)*86400000);return format(d,period===7?{weekday:'short'}:{day:'numeric',month:'short'})});
 return `<section class="panel bchart">${title('Automated replies',btn('period','Last '+period+' days','down',false,'smallbtn'))}
 <div class="plot"><div class="rollup"><b class="big">${sum}</b><span class="hint">accepted by the sender</span></div>
 <div class="trendline"><div class="yticks">${[3,2,1].map(i=>`<span>${i*scale}</span>`).join('')}<span>0</span></div>
 <svg class="graph" viewBox="0 0 540 120" preserveAspectRatio="none" role="img" aria-label="${sum} automated replies over ${period} days">
 <defs><linearGradient id="jade" x1="0" x2="0" y1="0" y2="1"><stop stop-color="#15aa98" stop-opacity=".24"/><stop offset="1" stop-color="#29c7b7" stop-opacity=".014"/></linearGradient></defs>
 ${[0,40,80,120].map(y=>`<path d="M0 ${y}h540" stroke="#dce5eb" stroke-dasharray="3 4" vector-effect="non-scaling-stroke"/>`).join('')}
 <path d="${line}L540 120H0Z" fill="url(#jade)"/>
 <path d="${line}" stroke="#049786" stroke-width="2.7" fill="none" stroke-linecap="round" vector-effect="non-scaling-stroke"/>
 ${points.map(([x,y],i)=>`<circle cx="${x}" cy="${y}" fill="white" stroke="#049786" stroke-width="2" r="3.3" vector-effect="non-scaling-stroke"><title>${data[i]} replies</title></circle>`).join('')}</svg>
 <div class="ticks">${labels.map(l=>'<span>'+l+'</span>').join('')}</div></div></div></section>`
}
function topBar(){
 return `<header class="btop row">${menu()}<div class="bread row">${design===2?go('home','Overview','backlink'):'Workspace'} ${I('next',14)}<b>${design===2?'AI Assistant':'Overview'}</b></div>
 ${design===2?go('home',I('view',15)+' Overview','mobileback'):''}
 <div class="mar row">${ctl('refresh','Refresh workspace','sync')}${live()}</div><span class="sep"></span>${pause('smallbtn')}${alarm()}</header>`
}
function B(){
 return `<div class="app b">${rail()}<div style="min-width:0">${topBar()}
 <main class="bcontent"><div class="between welcome"><div><h1>${greeting()}</h1><p class="row">${datebar} <span>·</span> ${stamp} IST ${paused?' · Paused':''}</p></div>
 <div class="row gap8">${btn('assistant','Ask AI','spark')}${add()}</div></div>
 ${metrics()}<div class="bgrid">${queue()}${approval()}${chart()}<section class="panel asidefeed">${title('Recent activity',text('activity','View log'))}<div class="feed">${entries(4)}</div></section></div>
 <div class="between footer"><div class="row gap6">${I('shield',14)} Owner controls enabled</div><div class="row gap6">${I('cal',13)} Mon–Sat · 9:00 AM IST</div></div></main></div></div>`
}
function orb(){
 let mesh='';
 for(let i=0;i<105;i++){
    const u=i*Math.PI*2/105, pts=[];
    for(let j=0;j<95;j++){
      let t=j*Math.PI*2/94;
      let r=48+15*Math.sin(2*t+u)+6*Math.cos(3*t-u);
      let x=100+r*Math.cos(t)+17*Math.sin(u),y=89+r*Math.sin(t)+14*Math.cos(u+1.8*t/3)*Math.sin(t)-6*Math.cos(u);
      pts.push(x.toFixed(1)+','+y.toFixed(1));
    }
    mesh+='<path d="M'+pts.join('L')+'Z"/>';
 }
 return `<div class="orb" aria-hidden="true"><svg viewBox="0 0 200 180" fill="none"><defs><linearGradient id="iris" x1=".15" y1=".15" x2=".8" y2=".92"><stop stop-color="#4667f8"/><stop offset=".3" stop-color="#9d79fb"/><stop offset=".53" stop-color="#d988ff"/><stop offset=".78" stop-color="#7258eb"/><stop offset="1" stop-color="#4866ed"/></linearGradient><radialGradient id="mist"><stop stop-color="white"/><stop offset=".56" stop-color="#e8d9ff"/><stop offset="1" stop-color="#e4e6ff" stop-opacity="0"/></radialGradient></defs><circle cx="100" cy="90" r="72" fill="url(#mist)"/><g stroke="url(#iris)" stroke-width=".65" stroke-opacity=".66" transform="rotate(-28 100 90)">${mesh}</g><path fill="#6957e2" d="M100 72Q101 88 117 89Q101 90 100 106Q99 90 83 89Q99 88 100 72"/><path fill="#9074ef" d="M112 70Q113 77 120 78Q113 79 112 86Q111 79 104 78Q111 77 112 70"/></svg></div>`
}
const artwork=orb();
function composer(){
 return `<form class="composer"><textarea rows="2" maxlength="400" aria-label="Ask WA Scheduler" placeholder="Ask about DSU reports, approvals or schedules…">${esc(draft)}</textarea><div class="between"><div class="row gap8">${ctl('studio','Choose a report','clip')}<span class="sep"></span>${go('groups',I('layers',15)+' DSU '+I('down',13),'muted small')}</div><div class="row gap6">${ctl('voice','Voice input','mic')}<button type="submit" title="Ask assistant" aria-label="Ask assistant" class="btn">${I('up',20,2.2)}</button></div></div></form>
 <div class="chips">${btn('askQueue','What’s scheduled?','cal')+btn('askReview','Check approvals','approval')+btn('askSummary','Summarise activity','activity')}</div>`
}

function chatReply(){
 const messages=state.messages.filter(m=>m.channel==='owner').reverse().concat(localMessages);
 return messages.length?`<div id="thread" aria-label="Private DSU conversation" role="log" tabindex="0">${messages.map(m=>
 `<div class="myquery">${esc(m.question)}</div><div class="assistantReply">${esc(m.text)}<div class="mt8">${text(m.action,'Open '+({perf:'performance',calendar:'schedule',inbox:'inbox',activity:'activity',pause:'owner controls',review:'approvals',studio:'Report studio'}[m.action]||'details'))}</div></div>`).join('')}</div>`:''
}
const dayLabel=d=>format(state.calendar[d].date+'T12:00:00+05:30',{weekday:'long',day:'numeric',month:'long'});
function week(){
 return `<div class="sweek between">${state.calendar.slice(0,7).map((d,i)=>go('day'+i,`<span class="dow">${dayLabel(i).slice(0,3)}</span><span class="date">${Number(d.date.slice(-2))}</span>`,'stack'+(selected===i?' sel':'')+(d.active?'':' off'),dayLabel(i))).join('')}</div>`
}
function fcard(i,d=0){
 return go(d?'calendar':keys[i],`<div class="between">${dataIcon(i)}${badge(i,d)}</div><div class="cellname">${titles[i]}</div><div class="meta">${groups[i]}</div>${!d?fileIcons(i):''}`,'item focusReport')
}
function focus(d){
 const day=state.calendar[d];
 return `<aside class="focus"><div class="between"><div><h2>${d?'Schedule':'Today’s schedule'}</h2><div class="meta">${dayLabel(d)}</div></div>${ctl('calendar','Open schedule','cal','bordered')}</div>
 ${week()}<div class="topline"></div>
 <div class="between time"><div class="row gap6">${I('clock',14)} 9:00 AM IST</div><span class="muted">${day.active?'2 deliveries':'No delivery'}</span></div>
 ${day.active||!d?`<div class="focuslist">${fcard(0,d)+fcard(1,d)}</div>`:`<div class="empty">${I('cal',24)}${esc(day.reason)}</div>`}
 <div class="topline mt24"><div class="between groups"><h3>DSU groups</h3>${text('groups','Manage')}</div>${groupRow(0)+groupRow(1)}</div></aside>`
}
function C(){
 const [key,flag,name,description,action]=brief(),thread=chatReply();
 return `<div class="app c">${rail()}<div class="cmain">${topBar()}<div class="cworkspace"><main class="chat ${thread?'talking':''}">
 <div class="chatIntro">${artwork}<h1>${greeting().replace(', ',', <span>')}.</span></h1><p>${paused?'Outgoing messages are paused.':issues().length?'Your DSU queue needs attention.':'Ask about your DSU reports, schedules and approvals.'}</p></div>
 ${thread}${composer()}
 <div class="brief"><div class="between introline"><div class="row gap6">${I('spark',16)} DSU brief</div><small>${stamp} IST</small></div>
 ${go(key,tile(key==='exc'?'sound':'shield',issues().length?'orange':'purple')+
 `<div><h3>${name}</h3><p class="hint">${description}</p><span class="link">${action} ${I('right',15)}</span></div>`,'panel row gap16')}
 </div><div class="chatNote">Private to you · ${state.model?'AI intent matching enabled':'Verified DSU commands'} · ${state.storage?'90-day history':'Session only'}</div>
 </main>${focus(selected)}</div></div></div>`
}
function draw(){
 datebar=dayLabel(0)+' '+state.calendar[0].date.slice(0,4);
 stamp=clock(state.now);paused=state.paused;
 $('views').innerHTML='<div class="stage">'+(design===2?C():B())+'</div>';
 document.querySelector('.rail .navitem.sel').setAttribute('aria-current','page');
 const thread=$('thread');
 if(thread)thread.scrollTop=thread.scrollHeight;
}
function show(title,body){
 const m=$('modal');
 m.innerHTML=`<section class="sheet stack ${design===2?'c':'b'}"><header class="dtitle between bottomline"><h2 id="sheetTitle">${title}</h2>${ctl('close','Close','x','bordered')}</header><div class="sheetBody">${body}</div><footer class="sheetfooter row">${I('shield',16)} DSU · Owner only · India Standard Time</footer></section>`;
 if(!m.open)m.showModal();
 m.querySelector('.sheet').scrollTop=0;
}
const heading=(t,body)=>`<h1>${t}</h1><p class="hint mt8">${body}</p>`;
const stack=(html)=>'<div class="stack gap16">'+html+'</div>';

function closeDrawer(){active='';if(modal.open)modal.close()}
function report(i){
 const r=run(i),kind=kinds[i],day=state.calendar[0],late=+state.now.slice(11,13)>=9;
 const filelist=(r?.files||[]).map((f,n)=>go('file'+n,tile(f.endsWith('.png')?'image':'sheet','sky',16)+info(esc(f),'Download verified version')+I('arrow',15),'lineentry')).join('');
 const review=(r?.review||[]).map((x,n)=>`<div class="note"><b>${esc(x.course)} · ${esc(x.ref)}</b><p>${esc(x.reason)}</p><div class="hint">${x.calls||0} calls · ${x.answered||0} answered · ${x.transcript?'Transcript available':'No transcript'}</div>${x.signature&&['held','missed'].includes(r.state)?text('audit'+n,'Record verified call evidence'):''}</div>`).join('');
 const editable=!r||['pending','blocked','ready','held','missed'].includes(r.state);
 const ready=r?.files.length&&editable&&['held','ready','missed'].includes(r.state);
 let actions='';
 if(r?.recoverable&&state.health?.[kind]&&!paused)actions+=btn('recoverReview','Review missing files','shield',true);
 if(ready){
   if(r.state==='held'&&!late)actions+=btn('approve','Approve this version','check',true);
   actions+=btn('hold','Keep on hold','pause');
   if(late&&state.enabled&&state.health?.[kind]&&!paused)actions+=btn('release','Review immediate send','arrow');
 }
 if(day.active&&state.storage&&editable)actions+=btn('prepare',r?'Refresh from InsightDesk':'Prepare from InsightDesk','sync',!ready);
 if(!day.active)actions+=btn('new','Review calendar','cal');
 if(!state.storage)actions+=btn('connect','Storage setup','plug');
 if(editable&&r)actions+=btn('skip','Skip today’s run','x')+(r.state==='held'?btn('reject','Reject report','x'):'');
 const summary=r?.metrics||{};
 show(titles[i],stack(`<div class="between">${dataIcon(i)}${badge(i)}</div>${head(groups[i],dayLabel(0)+' · 9:00 AM IST')}
 <p class="hint">${i?'Lead Intelligence · Exceptions image and three restricted Excel workbooks':'Course Performance · Daily and cumulative images, followed by Applications'}</p>
 ${r?.reason?`<div class="alert">${esc(r.reason)}</div>`:''}
 ${r?.checked?`<div class="hint">Checked ${clock(r.checked*1000)} IST · ${r.sent||0} of ${r.count||0} files accepted</div>`:''}
 ${summary.paid!=null?`<div class="note">${summary.paid} paid leads · ${summary.late} unattempted · ${summary.review} for review · ${summary.junk} Junk<br>${summary.overlap} in both review and Junk lists</div>`:summary.day?`<div class="note">${esc(summary.day)} · ${summary.leads} leads · ₹${Math.round(summary.spend).toLocaleString('en-IN')} spend</div>`:''}
 ${filelist?'<div class="stack">'+filelist+'</div>':''}
 ${Object.keys(r?.receipts||{}).length?'<div class="note">'+Object.entries(r.receipts).map(([id,s])=>'File '+(Number(id.split('-').at(-1))+1)+' · '+esc(s)).join('<br>')+'</div>':''}
 ${review?'<div class="eyebrow">Evidence review</div>'+review+'<p class="hint">Approval preserves unverified labels. Refresh to check for new evidence.</p>':''}
 ${editable?`<div class="note">${!state.enabled?'Sending is off. ':''}${!day.active?esc(day.reason):late?'The 9 AM slot has passed. No automatic backlog delivery.':'Approval applies only to this version. The other delivery is independent.'}</div>`:''}${actions}`))
}
function inboxItem(m){
 const i=kinds.indexOf(m.channel),editable=['draft','manual'].includes(m.state);
 return `<div class="panel stack gap8" style="padding:14px">${head(groups[i],esc(m.state)+' · '+clock(m.at*1000))}
 <div class="note">${esc(m.question)}</div>${editable?`<label>Private draft<textarea id="reply-${m.id}" rows="4" maxlength="1500">${esc(m.text)}</textarea></label>
 ${btn('edit:'+m.id,'Save reviewed draft','check')+btn('dismiss:'+m.id,'Dismiss','x')}
 ${state.enabled&&state.health?.[m.channel]&&!paused&&m.edited?btn('reply:'+m.id,'Review send','arrow',true):''}`:`<p>${esc(m.text)}</p>`}</div>`
}
function detail(key){
 active=key;
 const base=(name,t,s,body)=>show(name,stack(heading(t,s)+body));
 if(keys.includes(key))return report(keys.indexOf(key));
 if(key==='menu')return show('WA Scheduler',stack(`<div class="stack">${views.map((_,n)=>navItem(n)).join('')}</div><a href="/">Operations Command Center</a>`));
 if(key==='studio')return base('Report studio','DSU report library','Two independent InsightDesk deliveries.',fcard(0)+fcard(1)+text('calendar','Open schedule'));
 if(key==='groups')return base('Clients & groups','DSU','Only these two groups are in scope.',groupRow(0)+groupRow(1));
 if(key.startsWith('group')){
   const i=Number(key.at(-1)),manual=state.settings.takeover.includes(kinds[i]);
   return base('DSU group',groups[i],manual?'Manual replies':i?'Monitor and draft':'Approved routine requests only',
    `<div class="note">Only explicitly authorised contacts can make requests. Group membership does not grant permissions.</div>`+
    btn(manual?'restore':'takeover',manual?'Restore reply policy':'Take over replies','chat',true)+text('inbox','Open inbox')+text(keys[i],'View report'))
 }
 if(key==='inbox'){
   const items=state.messages.filter(m=>m.channel!=='owner');
   return base('Smart inbox','Group conversations','Only messages from authorised DSU contacts.',groupRow(0)+groupRow(1)+(items.map(inboxItem).join('')||'<div class="note">No eligible messages yet.</div>'))
 }
 if(key==='calendar')return base('DSU schedule','9:00 AM IST','Monday to Saturday · DSU closures and public holidays excluded',
  week()+head(dayLabel(selected),esc(state.calendar[selected].reason))+(state.calendar[selected].active?(selected?'<div class="note">Performance Reports and Lead Exceptions · 9:00 AM</div>':fcard(0)+fcard(1)):'')+
  `<p class="hint">A skipped working calendar date gets its own daily table in the next delivery.</p>${btn('new','Review working days','cal',true)}`);
 if(key==='new'){
   const s=state.settings,day=state.calendar[0].date;
   return base('Edit schedule','DSU working calendar','Both deliveries run at 9:00 AM IST. Sundays are always excluded.',
    `<form id="calendarForm" class="stack gap16">
    <label>First covered send date<input required type="date" min="2026-12-03" max="${day}" name="start" value="${s.start||day}"></label>
    <label>Calendar checked through<input required type="date" min="${day}" name="through" value="${s.through||''}"></label>
    <label>Calendar source<input required maxlength="120" name="source" placeholder="Karnataka public holidays and DSU closures" value="${esc(s.source||'')}"></label>
    <label>Holidays and closures, one date per line<textarea name="holidays" rows="5" placeholder="YYYY-MM-DD">${s.holidays.join('\n')}</textarea></label>
    <p class="hint">Saving replaces the reviewed calendar and clears unsent approvals for today. The first run covers the preceding day.</p>
    <button class="btn" type="submit">Confirm reviewed dates</button></form>`)
 }
 if(key==='pause')return base('Owner controls',paused?'Resume DSU messages?':'Pause all DSU messages?',paused?'Future schedules resume. Missed slots and old replies stay unsent.':'Stop new scheduled submissions and automatic replies. Preparation continues. Previously accepted files cannot be recalled.',
    btn('confirmPause',paused?'Resume':'Pause all',paused?'play':'pause',true)+btn('close','Cancel'));
 if(['notifications','review','tasks'].includes(key)){
   const pending=issues().map(r=>fcard(kinds.indexOf(r.kind))).join('');
   return base('Private decisions',pending?'Needs your attention':'No report decisions pending','Only you can approve or skip a report.',pending+
     (drafts().length?text('inbox',drafts().length+' private drafts'):'')+(!state.enabled?text('connect','Review setup'):'')+text('studio','Report studio'));
 }
 if(key==='activity')return show('Activity log',head('DSU activity','Newest first · India Standard Time')+entries());
 if(key==='analytics')return show('Analytics',head('DSU replies','Accepted automatic replies only.')+`<div class="panel mt24">${chart().replaceAll('jade','sheetgraph')}</div>`);
 if(key==='connect')return base('Connections',online()?'Sender verified':state.enabled?'Check sender':'Sending off',kinds.map((k,i)=>titles[i]+' · '+(state.health?.[k]?'Verified':'Unverified')).join(' / '),
   `<div class="note">Encrypted storage · ${state.storage?'Configured':'Needs setup'}<br>WhatsApp gateway · ${state.configured?'Configured':'Needs setup'}<br>Production release · ${state.enabled?'Enabled':'Disabled'}<br>Calendar · ${state.settings.through?'Reviewed through '+state.settings.through:'Not reviewed'}</div>
   <p class="hint">Connection settings are held on the server. No WhatsApp session is stored in this browser.</p>`+text('new','Review calendar')+text('legacy','Open existing PC queue'));
 if(key==='auto')return base('Automations','DSU workflow','Two independent jobs, both in India Standard Time.',
   '<div class="note">6:30 AM · Preflight<br>7:00 AM · Review lead evidence<br>8:00 AM · Generate files<br>8:30 AM · Validate each bundle<br>8:55 AM · Recheck evidence<br>9:00 AM · Submit cleared files<br>9:10 AM · Reconcile acknowledgements</div>'+text('calendar','Working calendar')+pause());
 if(key==='settings')return base('Settings',esc(state.owner),'Owner · DSU · India Standard Time',
   `<div class="stack">${[8,10,11,12,5,7].map(navItem).join('')}</div>${pause()}<a href="/">Operations Command Center</a>`);
 if(key==='memory')return base('Memory','Private history','Private conversations are kept for 90 days. Activity and delivery metadata are kept for one year.',
   state.messages.filter(m=>m.channel==='owner').map(m=>`<div class="note">${esc(m.question)}<br>${text('delete:'+m.id,'Delete private exchange')}</div>`).join('')||'<p>No saved conversations.</p>');
 if(key==='voice')return base('Voice input','Dictate a question','Speech recognition may use your browser’s speech service. Review the text before submitting.',
   window.SpeechRecognition||window.webkitSpeechRecognition?btn('listen','Start dictation','mic',true):'<p>Speech recognition is unavailable here. Use keyboard dictation or type your question.</p>');
}

const escapeHtml=esc;
const root='/wa-scheduler/dsu';
function notify(msg){
 clearTimeout(timer);
 const out=$('feedback');
 out.textContent=msg;out.hidden=false;
 timer=setTimeout(()=>out.hidden=true,4800);
}
function gate(message,legacy=false){
 closeDrawer();
 state=null;draft='';localMessages=[];
 $('views').innerHTML=`<section class="gate stack gap16">${brand}<h1>DSU workspace</h1><p>${esc(message)}</p>
 ${legacy?btn('legacy','Open existing PC queue','clock'):''}<a href="/">Back to Operations Command Center</a></section>`
}
async function api(method,path,body,download=false){
 const token=localStorage.getItem('adoptima_token');
 if(!token){gate('Sign in to open your private workspace.');throw Error('Sign in required')}
 const res=await fetch('/api'+path,{method,headers:{Authorization:'Bearer '+token,'Content-Type':'application/json'},cache:'no-store',body:body?JSON.stringify(body):undefined});
 if(!res.ok){
   const error=await res.json().catch(()=>({}));
   if(res.status===401||res.status===403)gate(res.status===401?'Sign in again to continue.':'Access is limited to the configured DSU owner. The existing queue remains available to administrators.',res.status===403);
   throw Error(typeof error.detail==='string'?error.detail:'Unable to verify this request. Check the inputs and refresh.')
 }
 return download?res.blob():res.json()
}
async function refresh(){
 const next=await api('GET',root);
 if(next.client!=='DSU')throw Error('Unexpected workspace');
 state=next;draw();
}
async function command(data){
 state=await api('POST',root+'/control',{revision:state.settings.revision,...data});
 closeDrawer();draw();
 if(data.action==='prepare')detail(keys[kinds.indexOf(data.kind)]);
 else notify('DSU controls updated')
}
async function ask(question){
 if(!question.trim())return;
 const response=await api('POST',root+'/ask',{text:question.trim()});
 if(!state.storage)localMessages.push({...response,question});
 draft='';design=2;
 if(location.hash!=='#assistant')history.pushState(null,'','#assistant');
 closeDrawer();await refresh();
}
function navigate(){
 closeDrawer();design=fromHash();if(state)draw();window.scrollTo(0,0)
}
function confirmAction(key,label,description,action){
 active=key;
 show(label,stack(`<p>${description}</p>${btn(action,label,'check',true)}${btn('close','Cancel')}`));
}
async function act(key){
 if(key==='close')return closeDrawer();
 if(key==='legacy'){closeDrawer();return window.openWaSchedules()}
 if(key==='refresh'){closeDrawer();return refresh()}
 if(key.startsWith('audit')){
    const index=Number(key.slice(5)),row=run(1).review[index];
    show('Recording review',stack(head(esc(row.course)+' · '+esc(row.ref),esc(row.reason))+
      `<form class="stack gap16" id="assessment" data-index="${index}">
       <p class="hint">Use this only after listening to the recording. Missing audio must stay unverified.</p>
       <label>Call time and audio offset<input required name="reference" placeholder="11:30 IST 00:24" pattern="([01][0-9]|2[0-3]):[0-5][0-9] IST [0-9]{2,3}:[0-5][0-9]"></label>
       <label>Disposition<select name="outcome"><option>Clarification</option><option>Confirmed</option><option value="Exclude">Exclude disproved flag</option></select></label>
       <label ${row.junk?'':'hidden'}>Reason evidence<select name="support"><option>Unverified</option><option>Partial</option><option>Supported</option></select></label>
       <label ${row.junk?'':'hidden'}>Does the recording and LSQ history confirm the lead is irrelevant?<select name="relevance"><option value="Unknown">Insufficient evidence</option><option value="Not confirmed">Reviewed � irrelevance not confirmed</option><option value="Irrelevant">Confirmed irrelevant</option></select></label>
       <label class="row"><input style="width:auto" type="checkbox" required> I reviewed this recording.</label>
       <button type="submit" class="btn">Save evidence and refresh</button></form>`));
    return
 }
 if(key==='assistant'||key==='home'){
    history.pushState(null,'',key==='home'?'#overview':'#assistant');return navigate()
 }
 if(key==='listen'){
    closeDrawer();
    const speech=new (window.SpeechRecognition||window.webkitSpeechRecognition)();
    speech.lang='en-IN';speech.onresult=e=>{draft=e.results[0][0].transcript;draw()};
    speech.onerror=()=>notify('Voice input unavailable. Type your question instead.');speech.start();return notify('Listening…')
 }
 if(key.startsWith('ask'))return ask({askQueue:'What’s scheduled?',askReview:'Check approvals',askSummary:'Summarise activity'}[key]);
 if(key.startsWith('day')){selected=Number(key.at(-1));draw();if(modal.open)detail('calendar');return}
 if(key==='period'){period=period===7?14:7;draw();if(modal.open)detail('analytics');return}
 if(key==='confirmPause')return command({action:paused?'resume':'pause'});
 if(['restore','takeover'].includes(key))return command({action:key,kind:kinds[Number(active.at(-1))]});
 if(key.includes(':')){
   const [action,id]=key.split(':'),m=state.messages.find(m=>m.id===id);
   if(action==='reply')return confirmAction('inbox','Send reviewed reply',esc(groups[kinds.indexOf(m.channel)])+'<br><br>'+esc(m.text),'send:'+id);
   if(action==='delete')return confirmAction('memory','Delete this private exchange?','This removes the saved question and answer.','remove:'+id);
   state=await api('POST',root+'/messages/'+id,{action:action==='remove'?'delete':action,revision:m.revision,text:action==='edit'?$('reply-'+id).value:''});
   draw();return detail(action==='remove'?'memory':'inbox')
 }
 const i=keys.indexOf(active);
 if(i!==-1){
   const r=run(i);
   if(key.startsWith('file')){
     const n=Number(key.slice(4)),link=document.createElement('a');
     const blob=await api('GET',root+'/files/'+r.id+'/'+n+'?version='+encodeURIComponent(r.version),null,true);
     link.href=URL.createObjectURL(blob);link.download=r.files[n];link.click();
     setTimeout(()=>URL.revokeObjectURL(link.href),10000);return
   }
   if(key==='release')return confirmAction(active,'Send now',titles[i]+' · '+groups[i]+'<br>Send the approved attachments within five minutes. Unverified labels stay visible.','send');
   if(['skip','reject'].includes(key))return confirmAction(active,key==='skip'?'Skip today’s report':'Reject this version',titles[i]+' will not be submitted today.','confirm-'+key);
   if(key==='recoverReview')return confirmAction(active,'Send confirmed missing files',esc(groups[i])+'<br><br>'+r.files.slice(r.sent).map(esc).join('<br>'),'recover');
   if(['confirm-skip','confirm-reject','send','recover','hold','approve'].includes(key)){
     return command({action:key.replace('confirm-',''),kind:kinds[i],version:r?.version||''})
   }
 }
 return detail(key)
}
async function work(fn){
 if(busy)return;
 busy=true;$('views').setAttribute('aria-busy','true');
 const current=modal.querySelectorAll('button:not([disabled])');
 current.forEach(b=>b.disabled=true);
 try{await fn()}
 catch(e){
   if(!state&&!$('views').querySelector('.gate'))gate('The workspace could not load. Refresh to try again.');
   if(modal.open){
      modal.querySelector('.alert-error')?.remove();
      const box=document.createElement('div');box.className='alert alert-error';box.role='alert';box.textContent=e.message;
      modal.querySelector('.sheetBody').prepend(box);modal.querySelector('.sheet').scrollTop=0
   }else notify(e.message)
 }finally{busy=false;current.forEach(b=>b.disabled=false);$('views').removeAttribute('aria-busy')}
}
const preparing=new Set();
async function prepareReport(){
 const index=keys.indexOf(active),kind=kinds[index];
 if(!kind||preparing.has(kind))return;
 preparing.add(kind);closeDrawer();notify('Checking InsightDesk. You can keep working.');
 try{
   await api('POST',root+'/control',{action:'prepare',kind});
   if(!busy&&!modal.open)await refresh();
   notify('Report check finished. Open Report studio for the result.')
 }catch(e){notify(e.message)}
 finally{preparing.delete(kind)}
}
document.addEventListener('click',e=>{
 if(e.target===modal){closeDrawer();return}
 const button=e.target.closest('[data-do]');
 if(button?.dataset.do==='prepare')return prepareReport();
 if(button)work(()=>act(button.dataset.do))
});
document.addEventListener('input',e=>{if(e.target.matches('.composer textarea'))draft=e.target.value});
document.addEventListener('keydown',e=>{
 if(e.target.matches('.composer textarea')&&e.key==='Enter'&&!e.shiftKey&&!e.isComposing){e.preventDefault();e.target.form.requestSubmit()}
});
document.addEventListener('submit',e=>{
 e.preventDefault();
 if(e.target.id==='assessment'){
    const r=run(1),item=r.review[Number(e.target.dataset.index)];
    const data={...Object.fromEntries(new FormData(e.target)),version:r.version,signature:item.signature};
    work(async()=>{state=await api('POST',root+'/assessment',data);draw();await prepareReport()})
 }else if(e.target.id==='calendarForm'){
    const payload=Object.fromEntries(new FormData(e.target));
    payload.holidays=payload.holidays.trim().split(/[,\s]+/).filter(Boolean);
    work(()=>command({action:'calendar',...payload}))
 }else if(e.target.matches('.composer'))work(()=>ask(draft))
});
modal.addEventListener('close',()=>{if(!modal.open)active=''});
window.addEventListener('hashchange',navigate);
window.addEventListener('storage',e=>{if(!e.key||e.key==='adoptima_token')location.reload()});
setInterval(()=>{if(state&&!document.hidden&&!modal.open&&!$('waQueue')&&!document.activeElement.matches('textarea,input'))work(refresh)},60000);
work(refresh);
