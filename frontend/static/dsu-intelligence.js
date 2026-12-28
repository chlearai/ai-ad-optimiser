function dsuEvidence(row, now) {
    const events = row.events || [];
    const feedback = events.filter(e => e.kind === 'Feedback');
    const calls = events.filter(e => ['Outbound','Inbound'].includes(e.kind));
    const outbound = calls.filter(e => e.kind === 'Outbound');
    const latest = feedback[0];
    const junk = [row.stage, row.callStatus, latest?.outcome, latest?.status]
        .some(v => /^junk\b/i.test(v || ''));
    const start = Date.parse(row.created);
    const at = e => Date.parse(e?.at);
    const times = outbound.map(at).filter(t => t >= start && t <= now);
    const firstDelay = Math.min(...times) - start;
    const timely = firstDelay <= 86400000;
    const mature = now - start >= 86400000;
    const eligible = mature && row.complete && times.length === outbound.length;
    const answered = e => /^(answered|connected|successfully connected)$/i.test(e.status);
    const missed = e => /^(missed|not ?answered|no answer|ringing no answer|busy|unanswered)$/i.test(e.status);
    const connected = calls.some(answered);
    const due = Date.parse(latest?.follow);
    const overdue = !row.submitted && due < now && !calls.some(e =>
        (e.kind === 'Outbound' || answered(e)) && at(e) >= due);
    const callbacks = calls.filter(e => e.kind==='Inbound' && missed(e)).map(e=>{
        const next = Math.min(...outbound.map(at).filter(t=>t>at(e)));
        const wait = (Number.isFinite(next)?next:now)-at(e);
        return {e, wait, pending:!Number.isFinite(next), late:wait>900000};
    });
    const short = calls.filter(e=>answered(e)&&Number.isFinite(e.seconds)&&e.seconds<30);
    const noAnswer = e => /no answer|not connected|not ?answered|unreachable|busy/i.test(e.status);
    const conflicts = new Map(), matched = new Set(), paired = new Map();
    for(const f of feedback){
        const near = calls.filter(e=>at(f)>=at(e)&&at(f)-at(e)<=900000)
            .sort((a,b)=>at(b)-at(a))[0];
        if(near){matched.add(near);paired.set(f,near)}
        if(noAnswer(f) && near && answered(near)) conflicts.set(f,'Answered log with no-answer feedback');
        else if(noAnswer(f) && (f.outcome||f.reason)) conflicts.set(f,'No-answer status with an outcome');
        else if(near && missed(near) && (f.outcome||f.reason)) conflicts.set(f,'Missed call with a recorded outcome');
    }
    const closure = events.find(e=>e.kind==='Stage' && /^junk\b/i.test(e.outcome));
    const cutoff = Number.isFinite(at(closure))?at(closure):now;
    const unsupported = junk && row.complete && !calls.some(e=>answered(e)&&(!e.at||at(e)<=cutoff));
    const interested = junk && events.some(e=>at(e)<=cutoff && (
        (e.kind==='Feedback' && (/^interested$/i.test(e.outcome)||/ready to fill form/i.test(e.note))) ||
        (e.kind==='Stage' && [e.status,e.outcome].some(s=>/^(interested|application expected)$/i.test(s)))));
    const parent = feedback.some(e=>/parent|guardian/i.test(e.reason));
    const transcripts = events.filter(e=>e.kind==='Transcript' && e.note);
    const unmatched = calls.filter(e=>answered(e)&&!matched.has(e)&&now-at(e)>900000);
    const missingFeedback = row.complete && unmatched.length>0;
    const mismatch = unsupported || conflicts.size>0;
    const flags = [
        unsupported && 'Junk without an answered call before closure',
        ...new Set(conflicts.values()),
        interested && 'Interest before Junk',
        parent && 'Parent objection',
        callbacks.length && `${callbacks.length} missed inbound`,
        short.length && `${short.length} short answered`,
        missingFeedback && 'Unmatched answered call',
        eligible&&!timely && 'No outbound log within 24h',
    ].filter(Boolean);
    return {...row,events,junk,latest,feedback,outbound,connected,overdue,eligible,timely,mature,firstDelay,
        calls,callbacks,short,conflicts,paired,unmatched,unsupported,interested,parent,transcripts,missingFeedback,mismatch,flags,
        answeredOut:outbound.filter(answered).length,
        hasNotes:!!(row.leadNote||events.some(e=>['Feedback','Note'].includes(e.kind)&&(e.note||e.reason))),
        agent:latest?.author || 'No feedback author',
        review:junk && !feedback.some(e=>e.reason||e.note) && !row.leadNote};
}

// Filter evidence by the selected exception. Multiple events stay in the
// same order across cells so each student occupies exactly one row.
function dsuClientFields(r,layout,now,fmt,elapsed){
    const missing=r.complete?'Not Recorded':'History Incomplete';
    const at=e=>Date.parse(e?.at);
    const time=e=>fmt(e?.at)||missing;
    const lines=(events,get)=>events.map(e=>String(get(e)||missing).replace(/[\r\n]+/g,' ')).join('\n')||missing;
    const clock=seconds=>Number.isFinite(seconds)?
        [Math.floor(seconds/3600),Math.floor(seconds/60)%60,seconds%60].map(n=>String(n).padStart(2,'0')).join(':'):missing;
    const status=e=>e?.outcome||e?.status;
    const connected=r.calls.filter(e=>/^(answered|connected|successfully connected)$/i.test(e.status));
    const stage=r.events.find(e=>e.kind==='Stage');
    const first=r.outbound.find(e=>at(e)===Date.parse(r.created)+r.firstDelay);
    const feedback=r.feedback.find(e=>e.note);
    const junk=r.events.find(e=>e.kind==='Stage'&&/^junk\b/i.test(e.outcome));
    const interest=r.events.find(e=>at(e)<=(junk?at(junk):now)&&(
        (e.kind==='Feedback'&&(/^interested$/i.test(e.outcome)||/ready to fill form/i.test(e.note)))||
        (e.kind==='Stage'&&[e.status,e.outcome].some(s=>/^(interested|application expected)$/i.test(s)))));
    const day=t=>new Date(t+19800000).toISOString().slice(0,10);
    const submitted=r.submitted?r.submittedDate:null;
    const submittedDay=/^\d{4}-\d{2}-\d{2}$/.test(submitted)?submitted:
        Number.isFinite(Date.parse(submitted))&&/^\d{4}-/.test(submitted)?day(Date.parse(submitted)):null;
    const createdDay=Number.isFinite(Date.parse(r.created))?day(Date.parse(r.created)):r.date;
    const days=(Date.parse(submittedDay)-Date.parse(createdDay))/86400000;
    const result={
        first:time(first),firstStatus:first?.status,previous:stage?.status,changed:time(stage),
        junkDate:time(junk),junkNote:r.latest?.note||r.leadNote||missing,latestNote:feedback?.note||r.leadNote||missing,
        lastCall:time(r.calls[0]),lastConnected:time(connected[0]),
        unanswered:r.outbound.filter(e=>/^(missed|not ?answered|no answer|ringing no answer|busy|unanswered)$/i.test(e.status)).length,
        submittedDate:submittedDay||submitted,days:days>=0?days:null,
        overdue:r.overdue?elapsed(now-Date.parse(r.latest.follow)):null,
        interestDate:time(interest),interestNote:interest?.note||interest?.outcome,
        availability:r.review?'No explanation recorded':'No matching feedback within 15 min',
        eventCount:r.events.length,lastEvent:time(r.events[0]),
        issues:[!r.complete&&'History Incomplete',!r.profile&&'Profile unavailable',!r.notesRead&&'Notes incomplete'].filter(Boolean).join(', ')
    };
    if(!r.complete){
        for(const key of ['attempts','connected','answered','unanswered','inbound','missed','talk','first','delay'])
            result[key]=missing;
    }else if(!first&&r.created&&!r.outbound.length){
        result.delay=elapsed(now-Date.parse(r.created))+' elapsed';
    }
    if(layout==='audit-notes'||layout==='audit-parent'){
        const notes=r.events.filter(e=>layout==='audit-parent'?e.kind==='Feedback'&&/parent|guardian/i.test(e.reason):
            ['Feedback','Note'].includes(e.kind)&&(e.note||e.reason));
        Object.assign(result,{feedbackDate:lines(notes,time),author:lines(notes,e=>e.author),
            disposition:lines(notes,status),objection:lines(notes,e=>e.reason),
            note:notes.length?lines(notes,e=>[e.note,layout==='audit-notes'&&e.reason].filter(Boolean).join(' · ')):r.leadNote});
    }
    if(['audit-waiting','audit-delayed','audit-missed'].includes(layout)){
        const list=r.callbacks.filter(c=>layout==='audit-waiting'?c.pending:layout==='audit-delayed'?c.late:true);
        Object.assign(result,{missedDate:lines(list,c=>time(c.e)),callback:lines(list,c=>c.pending?'No callback recorded':fmt(at(c.e)+c.wait)),
            wait:lines(list,c=>elapsed(c.wait)+(c.pending?' elapsed':'')),elapsed:lines(list,c=>elapsed(c.wait))});
    }
    if(layout==='audit-mismatch'){
        const rows=[...r.conflicts].map(([f,reason])=>({f,reason,call:r.paired.get(f)}));
        if(r.unsupported)rows.push({f:r.latest,reason:'Junk without an answered call before closure'});
        Object.assign(result,{callDate:lines(rows,x=>time(x.call)),callStatus:lines(rows,x=>x.call?.status),
            duration:lines(rows,x=>clock(x.call?.seconds)),disposition:lines(rows,x=>[status(x.f),x.f?.reason].filter(Boolean).join(' · ')||r.stage),
            note:lines(rows,x=>x.f?.note),mismatch:lines(rows,x=>x.reason)});
    }
    if(['audit-short','audit-unmatched','audit-ncx'].includes(layout)){
        const events=layout==='audit-ncx'?r.transcripts:layout==='audit-short'?r.short:r.unmatched;
        // Keep time-based associations labelled and leave ambiguous matches blank.
        function call(e){
            if(e.kind!=='Transcript')return e;
            const candidates=connected.filter(c=>at(e)>=at(c)&&at(e)-at(c)<=900000);
            return candidates.length===1?candidates[0]:null;
        }
        const related=e=>r.feedback.find(f=>call(e)&&r.paired.get(f)===call(e));
        Object.assign(result,{callDate:lines(events,e=>call(e)&&time(call(e))+(e.kind==='Transcript'?' (time match only)':'')),duration:lines(events,e=>clock(call(e)?.seconds)),
            transcript:lines(events,e=>time(e)+' · '+e.note),shortCount:r.short.length,
            disposition:lines(events,e=>status(related(e))),note:lines(events,e=>related(e)?.note)});
    }
    return result;
}

function dsuContactCsv(reason, contacts) {
    const quote = input => {
        const value = String(input ?? '').replace(/[\r\n\t]+/g,' ').trim();
        const safe = /^[=+@-]/.test(value) ? "'" + value : value;
        return '"' + safe.replace(/"/g,'""') + '"';
    };
    return '\uFEFF' + [
        ['Lead name','Mobile number','Email ID','Program','Source','Reason recorded in LSQ'],
        ...contacts.map(c=>[c.name,c.mobile,c.email,c.program,c.source,reason])
    ].map(row=>row.map(quote).join(',')).join('\r\n');
}

function dsuCharts(rows) {
    const muted='#9baebb', green='#11947a', amber='#df9237', blue='#3073ce', red='#cd4258';
    const unknown='History incomplete';
    function timing(r) {
        if (!r.complete || !r.created || (r.outbound.length && !Number.isFinite(r.firstDelay))) return unknown;
        if (!r.outbound.length) return r.mature?'No attempt >24h':'Window open';
        return r.timely?'Within 24h':r.firstDelay<=172800000?'Over 24–48h':'Over 48h';
    }
    const charts=[
        ['source','Paid lead source',r=>r.source,{'Google':blue,'Meta':'#8753b5'}],
        ['timing','First outbound attempt',timing,{'Within 24h':green,'Over 24–48h':'#edb331','Over 48h':'#e87c30','No attempt >24h':red,'Window open':muted}],
        ['stage','Current LSQ stage',r=>r.stage||'Unknown',{'Junk':'#d14a61','Not Connected':amber,'New':'#3173cf','Cold YTD':'#8761ac','Academic Counsellor Verified':green,'New Admin':'#8b9cac'}],
        ['reason','Junk disposition reasons',r=>r.junk?(r.latest?.reason||'No reason recorded'):null,
            {'Parents/Guardian did not Agree':'#c33f59','By Mistake Enquired':'#e78532','Taking Admission Somewhere Else':'#3673c5','Not Ready to Relocate to Bangalore':'#8951b5'}],
        ['connection','Call connectivity',r=>r.connected?'Answered':!r.complete?unknown:r.outbound.length?'No answer':'No outbound log',
            {'Answered':green,'No answer':amber,'No outbound log':muted}],
        ['application','Submitted applications',r=>r.submitted?r.program:null,{'B.Tech':'#2773bc','BCA':'#0f9387','School of Law':'#9864c0'}]
    ];
    return charts.map(([key,title,read,palette])=>{
        const counts=new Map(Object.keys(palette).map(k=>[k,0]));
        let total=0;
        for(const r of rows){
            const label=read(r);
            if(label==null)continue;
            counts.set(label,(counts.get(label)||0)+1);
            total++;
        }
        const parts=Array.from(counts,([label,value],i)=>({
            label,value,color:Object.hasOwn(palette,label)?palette[label]:`hsl(${(i*137+19)%360} 50% 45%)`
        }));
        return {key,title,read,total,parts};
    });
}

async function dsuIntelligence(brand = 'DSU') {
    const isDsi = brand === 'DSI';
    const inception = isDsi ? DSI_REPORT_INCEPTION : DSU_REPORT_INCEPTION;
    const endpoint = '/reports/' + brand.toLowerCase() + '/intelligence';
    const computeRange = isDsi ? computeDSIDateRange : computeDSUDateRange;
    const h = escapeHtml, root = $('reportContent'), account = selectedAccountId;
    const money = n => n == null ? '—' : '₹' + Math.round(n).toLocaleString('en-IN');
    const pct = (a,b) => b ? (a*100/b).toFixed(1).replace(/\.0$/,'')+'%' : '—';
    const stamp = t => t ? new Date(t).toLocaleString('en-IN',{timeZone:'Asia/Kolkata',day:'numeric',
        month:'short',hour:'2-digit',minute:'2-digit',hour12:false}) : '—';
    const count = (rows,key) => rows.filter(r=>r[key]).length;
    const group = (rows,key) => {
        const map = new Map();
        for (const r of rows) {
            if (!map.has(r[key])) map.set(r[key],[]);
            map.get(r[key]).push(r);
        }
        return map;
    };
    const table = (head,rows) => `<div class="li-scroll"><table><thead><tr>${head.split('|').map(v=>`<th>${v}</th>`).join('')}</tr></thead>
        <tbody>${rows.map(row=>`<tr>${row.map(v=>`<td>${v}</td>`).join('')}</tr>`).join('')}</tbody></table>
        ${rows.length?'':'<p>No matching records.</p>'}</div>`;
    root.innerHTML = (isDsi ? dsiTabBar() : dsuTabBar()) + `<section id="dsuLi">
      <style>
      #dsuLi{font-size:13px;line-height:1.5;color:var(--color-text-primary);min-width:0}
      #dsuLi header,#dsuLi .li-controls{display:flex;flex-wrap:wrap;align-items:center;gap:9px;margin:14px 0}
      #dsuLi header{justify-content:space-between}#dsuLi h2{font-size:22px;letter-spacing:-.6px}
      #dsuLi h3{font-size:15px;margin:21px 0 8px}
      #dsuLi p,#dsuLi small{color:var(--color-text-secondary);margin:6px 0;display:block}
      #dsuLi input,#dsuLi select,#dsuLi .li-ring,#dsuLi .li-scroll{border:1px solid var(--color-border);border-radius:10px;color:inherit;background:var(--color-bg-input);font:inherit}
      #dsuLi input,#dsuLi select{padding:7px;max-width:210px}
      #dsuLi .li-pick{display:grid;grid-template-columns:minmax(0,245px) minmax(0,380px) 1fr;gap:12px;align-items:end;margin:14px 0}
      #dsuLi .li-pick label{display:grid;gap:5px;font-size:12px;font-weight:600;min-width:0}
      #dsuLi .li-pick select{width:100%;min-width:0;max-width:none;height:38px;font-size:13px;font-weight:400}
      #dsuLi #liExport{justify-self:end;background:#087653;color:white;border:none;min-height:38px;white-space:nowrap}
      #dsuLi #liExport:disabled{opacity:.55;cursor:default}
      @container (max-width:690px){#dsuLi .li-pick{grid-template-columns:1fr}#dsuLi #liExport{width:100%}}
      #dsuLi .li-scroll{overflow:auto;max-height:500px}
      #dsuLi table{border-collapse:collapse;width:100%;font-size:12px;font-variant-numeric:tabular-nums}
      #dsuLi td,#dsuLi th{padding:11px;text-align:left;vertical-align:top;white-space:nowrap;border-bottom:1px solid var(--color-border);color:inherit}
      #dsuLi th{position:sticky;top:0;background:var(--color-bg-card);z-index:1}
      #dsuLi .li-wrap{white-space:normal;min-width:240px;max-width:440px;overflow-wrap:anywhere}
      #dsuLi{container-type:inline-size;scroll-margin-top:14px}
      #dsuLi .li-charts{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px;margin:16px 0}
      #dsuLi .li-chart{border:1px solid var(--color-border);border-radius:14px;padding:15px;background:var(--color-bg-card)}
      #dsuLi .li-chart h3{font-size:14px;margin:0 0 12px}
      #dsuLi .li-plot{display:grid;grid-template-columns:minmax(112px,40%) 1fr;align-items:center;gap:8px;min-height:160px}
      #dsuLi svg{width:100%;max-width:204px;justify-self:center}
      #dsuLi .li-arc{cursor:pointer;transform-origin:80px 80px;transition:transform .14s}
      #dsuLi .li-arc.li-hot,#dsuLi .li-arc[aria-pressed=true]{transform:scale(1.065)}
      #dsuLi .li-legend{display:grid;grid-template-columns:9px minmax(0,1fr) 2ch 6ch;align-items:center;gap:6px;border:0;background:transparent;color:inherit;width:100%;padding:6px 3px;cursor:pointer;text-align:left;font:inherit;font-size:12px;border-radius:5px;font-variant-numeric:tabular-nums}
      #dsuLi .li-legend i{width:9px;height:9px;background:var(--slice);border-radius:50%}
      #dsuLi .li-legend span{overflow-wrap:anywhere}
      #dsuLi .li-legend b,#dsuLi .li-legend span:last-child{text-align:right}
      #dsuLi .li-legend.li-hot,#dsuLi .li-legend[aria-pressed=true]{background:color-mix(in srgb,var(--slice) 14%,transparent)}
      #dsuLi .li-legend:disabled{opacity:.55;cursor:default}
      #dsuLi .li-chip{border:1px solid #92bfdc;background:#e8f4ff;color:#11476a;padding:5px 10px;border-radius:16px;cursor:pointer}
      #dsuLi #liTip{position:fixed;pointer-events:none;z-index:10000;border-radius:8px;max-width:min(340px,90vw);padding:9px 13px;color:white;background:#102f44;box-shadow:0 5px 18px #102f4430;font-weight:600}
      #dsuLi #liList{scroll-margin-top:14px}
      #dsuLi .li-actions{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
      @container (max-width:1120px){#dsuLi .li-charts{grid-template-columns:repeat(2,minmax(0,1fr))}}
      @container (max-width:730px){#dsuLi .li-charts{grid-template-columns:1fr}}
      @container (max-width:350px){#dsuLi .li-plot{grid-template-columns:1fr}}
      #dsuLi .li-summary{background:#103650;color:white;border-radius:12px;padding:18px;display:flex;flex-wrap:wrap;gap:18px 36px}
      #dsuLi .li-summary strong{display:block;font-size:21px}
      #dsuLi summary,#dsuLi a{cursor:pointer;color:#308bcd}
      #dsuLi .li-alert{border-left:3px solid #d99024;padding:4px 12px;margin:10px 0}
      #dsuLi .li-queues{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:8px;margin:12px 0}
      #dsuLi .li-queue{cursor:pointer;border:1px solid var(--color-border);border-radius:9px;text-align:left;background:var(--color-bg-card);color:inherit;padding:10px;font:inherit}
      #dsuLi .li-queue strong{font-size:17px;padding-right:10px;color:#2588d8}
      #dsuLi .li-queue:hover,#dsuLi [aria-pressed=true]{border-color:#2588d8;background:rgba(37,136,216,.08)}
      #dsuLi .li-event{padding:9px 0;border-bottom:1px solid var(--color-border)}
      #dsuLi .li-note{white-space:pre-wrap;max-height:270px;overflow:auto;padding:6px 0}
      #dsuLi .li-wrap details{min-width:260px}
      #liContacts{margin:auto;width:min(920px,94vw);max-height:90vh;overflow:auto;color:inherit;background:var(--color-bg-page);padding:22px;border:1px solid var(--color-border);border-radius:16px;box-shadow:0 20px 80px #0003}
      #liContacts::backdrop{background:rgba(10,24,45,.55)}
      #liContacts .li-scroll{max-height:50vh}
      #liContacts footer{display:flex;gap:10px;justify-content:flex-end;margin-top:18px}
      #liContacts button[hidden]{display:none}
      #dsuLi .li-reason{font:inherit;background:transparent;border:0;cursor:pointer;color:#247cca;text-decoration:underline;text-underline-offset:3px;text-align:left;white-space:normal}
      .dark-mode #dsuLi .li-reason{color:#79bcff}
      #dsuLi .li-reasons td:not(:first-child),#dsuLi .li-reasons th:not(:first-child){text-align:right}
      </style>
      <dialog id="liContacts" aria-labelledby="liReason">
        <header><h2 id="liReason"></h2><form method="dialog"><button class="btn" autofocus>Close</button></form></header>
        <p id="liContactStatus" role="status"></p><div id="liPeople"></div>
        <footer><button class="btn" id="liRetry" hidden>Retry</button><button class="btn btn-primary" id="liDownload" disabled>Download CSV</button></footer>
      </dialog>
      <header><div><h2>Lead Intelligence</h2><p>${brand} · Paid leads by creation date · Current outcomes · IST</p></div>
      <div class="li-actions"><button class="btn btn-secondary" id="liRefresh">Refresh report</button>
      <button id="liClear" class="btn btn-primary">Clear All Filters</button></div></header>
      <div id="liTip" role="tooltip" hidden></div>
      <div class="li-controls">
        <select id="liRange" aria-label="Period"><option value="inception">Season through yesterday</option><option value="today">Today</option><option value="yesterday">Yesterday</option><option value="last7">Last 7 days</option><option value="last30">Last 30 days</option><option value="custom">Custom dates</option></select>
        <input type="date" id="liStart" aria-label="From" min="${inception}"> to
        <input type="date" id="liEnd" aria-label="Through" min="${inception}">
        <button class="btn" id="liApply">Apply dates</button>
      </div><div id="liStatus" role="status"></div><div id="liFilters" class="li-controls"></div><div id="liBody"></div></section>`;
    const view=$('dsuLi'), body=$('liBody'), filters=$('liFilters'), status=$('liStatus');
    let generation=0, data, mode='all', graph='all', loading=false;
    const dimensions={program:'programs',source:'sources',campaign:'campaigns',agent:'feedback authors'};
    function preset() {
        const range={};
        computeRange($('liRange').value,range);
        if(range.start) {
            $('liStart').value=range.start < inception ? inception : range.start;
            $('liEnd').value=range.end;
        }
    }
    const auditKeys=['mismatch','unsupported','missed','waiting','delayed','interest','parent','short','unmatched','ncx'];
    const elapsed=ms=>Number.isFinite(ms)&&ms>=0 ? Math.floor(ms/3600000)+'h '+Math.floor(ms/60000)%60+'m' : '—';
    const leadLink=r=>`<a href="https://in21.leadsquared.com/LeadManagement/LeadDetails?LeadID=${encodeURIComponent(r.id)}" target="_blank" rel="noopener noreferrer">${h(r.id.slice(0,8))} ↗</a>`;
    function timelineOf(r) {
        return r.events.map(e=>{
            const callback=r.callbacks.find(c=>c.e===e);
            const duration=Number.isFinite(e.seconds)?`${e.seconds}s`:'';
            const when=callback?` · ${callback.pending?'No later attempt seen':'Next attempt after'} ${elapsed(callback.wait)}`:'';
            const meta=[e.status,e.outcome,duration,e.reason].filter(Boolean).map(h).join(' · ');
            const text=e.note?`<div class="li-note">${h(e.note)}</div>`:'';
            const transcript=e.kind==='Transcript'||e.kind==='Quality';
            const nearby=transcript && r.feedback.find(f=>{
                const lag=Date.parse(e.at)-Date.parse(f.at);
                return lag>=0 && lag<=900000;
            });
            const comparison=nearby
                ? `<p>Nearby feedback · ${stamp(nearby.at)} · ${h([nearby.status,nearby.outcome,nearby.reason,nearby.note].filter(Boolean).join(' · '))}</p>`
                : '<p>No feedback in the preceding 15 minutes.</p>';
            const remarks=transcript?`<details><summary>NCX ${h(e.kind)} · ${stamp(e.at)}</summary>${comparison}${text||'Text unavailable'}</details>`:text;
            return `<div class="li-event"><b>${stamp(e.at)} · ${h(e.kind)} ${h(e.author)}</b><br>${meta}${when}${e.follow?' · Next '+stamp(e.follow):''}
                ${r.conflicts.has(e)?`<div class="li-alert">${h(r.conflicts.get(e))}</div>`:''}${remarks}</div>`;
        }).join('');
    }
    let contactSession=0;
    async function showContacts(reason, leads) {
        const dialog=$('liContacts'), list=$('liPeople'), progress=$('liContactStatus');
        const button=$('liDownload'), retry=$('liRetry');
        const title=reason||'No reason recorded';
        $('liReason').textContent=title;
        button.disabled=true;
        retry.hidden=true;
        list.replaceChildren();
        const session=++contactSession;
        const active=()=>dialog.open && dialog.isConnected && session===contactSession && selectedAccountId===account;
        const records=new Map();
        dialog.onclose=()=>{
            ++contactSession;
            button.onclick=retry.onclick=null;
            list.replaceChildren();
            records.clear();
        };
        if(!dialog.open)dialog.showModal();
        const contacts=[];
        for(let i=0;i<leads.length;i+=6){
            progress.textContent=`Checking LSQ contacts · ${i} of ${leads.length}`;
            try{
                const batch=await api('POST',endpoint+'/contacts',{
                    reason,ids:leads.slice(i,i+6).map(r=>r.id)
                });
                if(!active())return;
                for(const c of batch)records.set(c.id,c);
            }catch{
                if(!active())return;
            }
        }
        list.innerHTML=table('Lead name|Mobile number|Email ID|Program|Source',leads.map(r=>{
            const c=records.get(r.id);
            if(!c||c.error)return [leadLink(r),'—',h(c?.error||'Unable to load contact'),h(r.program),h(r.source)];
            contacts.push({...c,program:r.program,source:r.source});
            return [h(c.name||'—'),h(c.mobile||'—'),h(c.email||'—'),h(r.program),h(r.source)];
        }));
        const failed=leads.length-contacts.length;
        const missing=contacts.filter(c=>!c.email).length;
        progress.textContent=`${contacts.length} of ${leads.length} contacts verified`+
            (missing?` · ${missing} without email`:'')+
            (failed?` · ${failed} unavailable. Only verified contacts are included.`:'');
        retry.hidden=!failed;
        retry.onclick=()=>showContacts(reason,leads);
        button.disabled=!contacts.length;
        button.textContent=`Download CSV (${contacts.length})`;
        button.onclick=()=>{
            const csv=dsuContactCsv(title,contacts);
            const url=URL.createObjectURL(new Blob([csv],{type:'text/csv;charset=utf-8'}));
            const link=document.createElement('a');
            link.href=url;
            link.download=brand+'-'+title.replace(/[^a-z0-9]+/gi,'-').slice(0,70)+'.csv';
            dialog.appendChild(link);
            link.click();
            link.remove();
            setTimeout(()=>URL.revokeObjectURL(url),30000);
        };
    }
    function auditPanel(rows, options, reasons) {
        const totalJunk=count(rows,'junk');
        const callbacks=rows.flatMap(r=>r.callbacks);
        const out=rows.flatMap(r=>r.outbound).length;
        const answered=rows.reduce((a,r)=>a+r.answeredOut,0);
        const cards=options.filter(o=>auditKeys.includes(o[0])).map(([key,label,test])=>
            `<button class="li-queue" data-mode="${key}"><strong>${rows.filter(test).length}</strong>${label}</button>`).join('');
        return `<h3>Call audit</h3>
            <p>${answered} of ${out} outbound calls answered (${pct(answered,out)}) · ${callbacks.length} missed inbound calls · ${callbacks.filter(c=>c.pending).length} without a later outbound attempt · ${callbacks.filter(c=>c.late).length} waited over 15 min</p>
            <div class="li-queues">${cards}</div>
            <p>Each button counts leads. Feedback is compared with the nearest preceding call within 15 minutes. Missed calls use elapsed time to the next outbound attempt, including overnight. Short calls are answered calls under 30 seconds. Flags require review.</p>
            ${callbacks.length?table('Missed inbound · IST|Lead|Program|Next outbound attempt|Wait',rows.flatMap(r=>r.callbacks.map(c=>[
                stamp(c.e.at),leadLink(r),h(r.program),c.pending?'None seen':stamp(Date.parse(c.e.at)+c.wait),elapsed(c.wait)+(c.late?' · Review':'')
            ]))):''}
            <h3>Actual Junk disposition reasons</h3>
            <p>${totalJunk} Junk leads in this selection. Select a reason to view contacts and download a CSV.</p>
            <div class="li-reasons">${table('Reason recorded in LSQ|Count|Percentage',
                reasons.map(([reason,rs],index)=>[
                    `<button type="button" class="li-reason" data-reason="${index}">${h(reason||'No reason recorded')}</button>`,
                    rs.length,pct(rs.length,totalJunk)]))}</div>
            ${rows.some(r=>!r.complete)?'<p>Results are provisional while activity histories are incomplete.</p>':''}`;
    }
    const selection=new Map();
    function clearAll(){
        selection.clear(); mode='all';graph='all';
        $('liRange').value='inception';preset();
        view.scrollIntoView({block:'start'});
        if(!data || data.start!==$('liStart').value || data.end!==$('liEnd').value)return refresh();
        filters.querySelectorAll('select').forEach(el=>el.value='');
        render();
    }
    $('liClear').onclick=clearAll;
    function chartView(charts){
        const labels=new Map([['Parents/Guardian did not Agree','Parent declined'],['By Mistake Enquired','Enquired by mistake'],
            ['Taking Admission Somewhere Else','Admission elsewhere'],['Not Ready to Relocate to Bangalore','Relocation declined'],
            ['Academic Counsellor Verified','Counsellor verified']]);
        const point=(angle,r)=>`${80+r*Math.sin(angle)} ${80-r*Math.cos(angle)}`;
        const tau=2*Math.PI;
        return charts.map(({key,title,total,parts},i)=>{
            let angle=0;
            const shapes=[],legend=[];
            parts.forEach(({label,value,color},j)=>{
                const fraction=total?value/total:0;
                const text=`${label} · ${value} of ${total} (${pct(value,total)})`;
                const attr=`data-segment="${i}-${j}" aria-label="${h(text)}" aria-pressed="${selection.get(key)===label}" style="--slice:${color}"`;
                legend.push(`<button type="button" class="li-legend" ${attr} ${value?'':'disabled'}>
                    <i></i><span>${h(labels.get(label)||label)}</span><b>${value}</b><span>${pct(value,total)}</span></button>`);
                if(!value)return;
                const end=angle+tau*fraction;
                const gap=fraction===1?0:Math.min(.012,fraction*.15);
                const a=angle+gap,b=end-gap,big=b-a>Math.PI?1:0;
                const path=`M${point(a,72)} A72 72 0 ${big} 1 ${point(b,72)} L${point(b,48)} A48 48 0 ${big} 0 ${point(a,48)} Z`;
                shapes.push(value===total?`<circle class="li-arc" ${attr} cx="80" cy="80" r="60" fill="none" stroke="${color}" stroke-width="24"/>`
                    :`<path class="li-arc" ${attr} fill="${color}" d="${path}"/>`);
                angle=end;
            });
            return `<article class="li-chart" data-chart="${key}"><h3>${title}</h3><div class="li-plot">
                <svg viewBox="0 0 160 160" aria-label="${h(title)}" role="group">
                <circle cx="80" cy="80" r="60" fill="none" stroke="var(--color-border)" stroke-width="23"/>
                ${shapes.join('')}<text x="80" y="81" text-anchor="middle" fill="currentColor" font-size="28" font-weight="700">${total}</text>
                <text x="80" y="99" text-anchor="middle" fill="currentColor" font-size="10">${key==='application'?'applications':key==='reason'?'Junk leads':'leads'}</text></svg>
                <div>${legend.join('')}</div></div></article>`;
        }).join('');
    }
    async function downloadExcel(visible,button,detailed=false){
        const layout=detailed?'detailed':graph==='audit'?(mode==='all'?'all':'audit-'+mode):graph;
        const fmt=t=>t?new Date(t).toLocaleString('en-GB',{timeZone:'Asia/Kolkata',hour12:false}):'';
        const windowName=dsuCharts(visible).find(c=>c.key==='timing').read;
        const records=visible.map(r=>{
            const connected=r.calls.filter(e=>/^(answered|connected|successfully connected)$/i.test(e.status));
            const durationKnown=connected.every(e=>Number.isFinite(e.seconds));
            const owners=r.events.filter(e=>e.kind==='Assignment'&&e.status).reverse();
            const notes=r.events.filter(e=>['Feedback','Note'].includes(e.kind)&&(e.note||e.reason));
            const issues=[!r.complete&&'Incomplete history',!r.notesRead&&'Notes incomplete',!r.profile&&'Profile incomplete',
                !durationKnown&&'Duration missing'].filter(Boolean);
            return {id:r.id,program:r.program,source:r.source,campaign:r.campaign,created:fmt(r.created)||r.date,
                owner:r.owner,owners:owners.map(e=>fmt(e.at)+' · '+e.status).join('\n'),
                first:Number.isFinite(r.firstDelay)?fmt(Date.parse(r.created)+r.firstDelay):'',delay:elapsed(r.firstDelay),
                window:windowName(r),attempts:r.outbound.length,answered:r.answeredOut,inbound:r.calls.length-r.outbound.length,
                connected:connected.length,missed:r.callbacks.length,talk:durationKnown?connected.reduce((n,e)=>n+e.seconds,0):null,
                stage:r.stage,outcome:r.latest?.outcome||r.latest?.status||r.callStatus,reason:r.latest?.reason,
                remarks:[r.leadNote,...notes.map(e=>[fmt(e.at),e.author,e.reason,e.note].filter(Boolean).join(' · '))].filter(Boolean).join('\n'),
                flags:[...r.flags,r.overdue&&'Follow-up due',r.review&&'Junk without explanation',
                    r.callbacks.some(c=>c.pending)&&'No callback seen',r.callbacks.some(c=>c.late)&&'Callback wait over 15 min'].filter(Boolean).join('\n'),
                follow:fmt(r.latest?.follow),application:r.application,submitted:r.submitted?'Yes':'No',coverage:issues.join(', ')||'Complete',
                ...(!detailed&&dsuClientFields(r,layout,Date.parse(data.asOf),fmt,elapsed))};
        });
        const prefix={reason:'Junk',application:'Applications',timing:'First_Attempt',stage:'Stage',connection:'Connectivity'};
        const category=$('liMode').selectedOptions[0]?.textContent.replace(/ \(\d+\)$/,'');
        const slug=[detailed&&'Detailed_Audit',prefix[graph],...selection.values(),category]
            .filter((s,i,a)=>s&&a.indexOf(s)===i).join('_').replace(/B\.Tech/g,'BTech').replace(/[^a-zA-Z0-9]+/g,'_').slice(0,110);
        const day=new Date().toLocaleDateString('en-GB',{day:'2-digit',month:'short',year:'numeric',timeZone:'Asia/Kolkata'}).replaceAll(' ','-');
        const label=button.textContent;
        button.disabled=true;button.textContent='Preparing Excel…';
        try{
            const res=await fetch(API+endpoint+'/excel?layout='+encodeURIComponent(layout),{method:'POST',
                headers:{'Content-Type':'application/json',Authorization:'Bearer '+token},body:JSON.stringify(records)});
            if(!res.ok)throw Error((await res.json().catch(()=>({}))).detail||'Excel download failed. Please retry.');
            const link=document.createElement('a');
            link.href=URL.createObjectURL(await res.blob());
            link.download=brand+'_'+slug+'_'+day+'.xlsx';link.click();
            setTimeout(()=>URL.revokeObjectURL(link.href),30000);
        }catch(e){toast(e.message,true)}
        finally{button.textContent=label;button.disabled=false}
    }
    function wireCharts(charts,visible){
        const tip=$('liTip');
        const jump=()=>{$('liList').scrollIntoView({block:'start'});};
        body.querySelectorAll('[data-segment]').forEach(el=>{
            const [i,j]=el.dataset.segment.split('-').map(Number);
            const chart=charts[i],part=chart.parts[j];
            if(!part.value)return;
            function show(e){
                const rect=el.getBoundingClientRect();
                tip.textContent=`${part.label}  ·  ${part.value} of ${chart.total}  (${pct(part.value,chart.total)})`;
                tip.hidden=false;
                const x=e.clientX||rect.left+rect.width/2,y=e.clientY||rect.top;
                tip.style.left=Math.max(8,Math.min(innerWidth-tip.offsetWidth-8,x-tip.offsetWidth/2))+'px';
                tip.style.top=(y>tip.offsetHeight+18?y-tip.offsetHeight-12:y+16)+'px';
                body.querySelectorAll(`[data-segment="${el.dataset.segment}"]`).forEach(n=>n.classList.add('li-hot'));
            }
            function hide(){
                tip.hidden=true;
                body.querySelectorAll('.li-hot').forEach(n=>n.classList.remove('li-hot'));
            }
            el.onpointerenter=el.onpointermove=el.onfocus=show;
            el.onpointerleave=el.onblur=hide;
            el.onclick=()=>{
                hide();
                if(selection.get(chart.key)===part.label)selection.delete(chart.key);
                else selection.set(chart.key,part.label);
                mode='all';graph=selection.has(chart.key)?chart.key:'all';
                render();jump();
            };
        });
        body.querySelectorAll('[data-remove]').forEach(el=>el.onclick=()=>{
            if(el.dataset.remove.startsWith('field-'))$('li_'+el.dataset.remove.slice(6)).value='';
            else {selection.delete(el.dataset.remove);if(graph===el.dataset.remove)graph='all'}
            render();
        });
        body.querySelectorAll('[data-clear]').forEach(el=>el.onclick=clearAll);
        $('liBack').onclick=()=>view.scrollIntoView({block:'start'});
        $('liAll').onclick=()=>{mode='all';graph=[...selection.keys()].at(-1)||'all';render();jump()};
        $('liExport').onclick=e=>downloadExcel(visible,e.currentTarget);
        $('liDetailed').onclick=e=>downloadExcel(visible,e.currentTarget,true);
    }
    function render() {
        $('liTip').hidden=true;
        const leads=data.leads.map(r=>dsuEvidence(r, Date.parse(data.asOf)));
        for(const [key,label] of Object.entries(dimensions)){
            const el=$('li_'+key), prev=el.value;
            const names=[...group(leads,key).keys()].sort();
            el.innerHTML=`<option value="">All ${label}</option>`+names.map(n=>`<option value="${h(n)}">${h(n)}</option>`).join('');
            el.value=names.includes(prev)?prev:'';
        }
        const chosen=k=>$('li_'+k).value;
        const baseRows=leads.filter(r=>Object.keys(dimensions).every(k=>!chosen(k)||r[k]===chosen(k)));
        const chartDefs=dsuCharts(baseRows);
        const rows=baseRows.filter(r=>chartDefs.every(c=>!selection.has(c.key)||c.read(r)===selection.get(c.key)));
        const charts=selection.size?dsuCharts(rows):chartDefs;
        const chips=[...selection,...Object.keys(dimensions).filter(chosen).map(k=>['field-'+k,chosen(k)])]
            .map(([k,label])=>`<button class="li-chip" data-remove="${h(k)}" aria-label="Remove ${h(label)}">${h(label)} ×</button>`).join('');
        const limited=selection.size>0;
        const n=rows.length, submitted=count(rows,'submitted'), eligible=rows.filter(r=>r.eligible);
        const sources=chosen('source')?[chosen('source')]:['Google','Meta'];
        const spend=(p,s)=>limited||chosen('agent')||chosen('campaign')||!data.spend[s]?null:Number(data.spend[s][p]||0);
        const programs=chosen('program')?[chosen('program')]:[...new Set([...rows.map(r=>r.program),
            ...sources.flatMap(s=>Object.keys(data.spend[s]||{}))])];
        const metrics=[];
        for(const p of programs) for(const s of sources) {
            const subset=rows.filter(r=>r.source===s&&r.program===p), cost=spend(p,s);
            if(subset.length||cost) metrics.push({p,s,cost,subset});
        }
        const spendFiltered = limited || chosen('agent') || chosen('campaign');
        const missingSpend = sources.some(source => !data.spend[source]);
        const hasSpend = sources.some(source => data.spend[source]);
        const partialSpend = isDsi && !spendFiltered && missingSpend && hasSpend;
        const total = spendFiltered || !hasSpend || (missingSpend && !partialSpend)
            ? null : metrics.reduce((sum, metric) => sum + (metric.cost ?? 0), 0);
        const googleOnly = partialSpend && Boolean(data.spend.Google);
        const costBasis = partialSpend && !googleOnly ? null : total;
        const calls=rs=>rs.reduce((a,r)=>a+r.outbound.length,0);
        const fraction=(a,b)=>`${a}/${b} · ${pct(a,b)}`;
        const options=[
            ['all','All leads',()=>true],['submitted','Applications',r=>r.submitted],
            ['timely','Within 24h',r=>r.eligible&&r.timely],['connected','Connected logs',r=>r.connected],
            ['notes','Notes or reasons',r=>r.hasNotes],['junk','Junk review',r=>r.junk],
            ['overdue','Follow-up due',r=>r.overdue],['late','No log within 24h',r=>r.eligible&&!r.timely],
            ['mismatch','Disposition mismatch',r=>r.mismatch],['unsupported','Junk without answer',r=>r.unsupported],
            ['missed','Missed inbound',r=>r.callbacks.length],['waiting','No callback seen',r=>r.callbacks.some(c=>c.pending)],
            ['delayed','Wait over 15 min',r=>r.callbacks.some(c=>c.late)],
            ['interest','Interest → Junk',r=>r.interested],['parent','Parent objection',r=>r.parent],
            ['short','Short calls',r=>r.short.length],['unmatched','Unmatched calls',r=>r.missingFeedback],
            ['ncx','NCX transcripts',r=>r.transcripts.length],
            ['missing','Junk without explanation',r=>r.review],['unknown','Incomplete history',r=>!r.complete],
            ['recovery','Application follow-up',r=>!r.submitted&&!r.junk&&/interest|application expected|started|initiated|incomplete/i.test([r.stage,r.application,r.latest?.outcome].join(' '))&&!/not interested/i.test([r.stage,r.latest?.outcome].join(' '))]];
        const tips=metrics.flatMap(({p,s,subset:r,cost})=>{
            const label=h(p+' · '+s);
            if(!r.length&&cost) return [label+' — '+money(cost)+' with no attributed leads. Check form delivery and source mapping.'];
            const junk=count(r,'junk'), late=r.filter(x=>x.eligible&&!x.timely).length;
            return [r.some(x=>x.parent)?label+' — review parental objections and prepare fee and housing information for interested families.':'',
                    r.some(x=>x.interested)?label+' — check application progress and contact preferences before any recovery call.':'',
                    r.some(x=>x.feedback.some(e=>/relocat/i.test(e.reason)))?label+' — check location targeting and make the campus location clear on the landing page.':'',
                    junk?label+' — review '+junk+' Junk dispositions before adjusting targeting.':'',
                    late?label+' — verify '+late+' missing or late first calls with counselling.':''].filter(Boolean);
        });
        const otherRows=baseRows.filter(r=>chartDefs.every(c=>c.key===graph||!selection.has(c.key)||c.read(r)===selection.get(c.key)));
        const activeChart=dsuCharts(otherRows).find(c=>c.key===graph);
        const categories=activeChart?[['all','All · '+activeChart.title,activeChart.total],
            ...activeChart.parts.map(p=>['part:'+p.label,p.label,p.value])]:
            (graph==='audit'?options:options.slice(0,1)).map(([key,label,test])=>[key,label,rows.filter(test).length]);
        const category=selection.has(graph)?'part:'+selection.get(graph):mode;
        if(!categories.some(([k])=>k===category))categories.push([category,selection.get(graph),0]);
        const visible=rows.filter(options.find(o=>o[0]===mode)[2]).filter(r=>!activeChart||activeChart.read(r)!=null);
        const details=visible.map(r=>{
            const feedback=r.feedback.find(e=>/^junk\b/i.test(e.outcome||e.status)&&(e.reason||e.note))
                || r.feedback.find(e=>e.reason) || r.feedback.find(e=>e.note);
            const evidence=feedback||r.events.find(e=>e.note);
            const reason=feedback?.reason||feedback?.note||r.leadNote||evidence?.note;
            const timeline=timelineOf(r);
            return [`${leadLink(r)}<small>${r.created?stamp(r.created):h(r.date)}</small>`,
                `${h(r.program)} · ${h(r.source)}<small class="li-wrap">${h(r.campaign)}</small>`,
                `${h(r.stage||'Unknown')}${r.junk?' · Junk review':''}<small>${h(r.application||'No application status')}</small><small>${h(r.owner||'Owner unavailable')}</small>`,
                `${r.answeredOut}/${r.outbound.length} outbound answered · ${r.feedback.length} feedback<small>First attempt · ${elapsed(r.firstDelay)}</small><small>${r.timely?'Within 24h':r.eligible?'No log within 24h':!r.mature&&r.created?'Window open':'Unverified'}</small>${h(r.latest?.outcome||r.latest?.status||r.callStatus||'')}`,
                `<div class="li-wrap">${r.flags.length?'<div class="li-alert">'+r.flags.map(h).join('<br>')+'</div>':''}<strong>${h(reason||(!r.complete?'History incomplete':r.junk?'No reason found':'No remarks found'))}</strong>
                <small>${feedback?'Feedback · '+stamp(feedback.at)+' · '+h(feedback.author):reason?'Context only · verify disposition':''}</small>
                ${feedback?.reason && feedback?.note?'<p>'+h(feedback.note)+'</p>':''}
                ${!r.notesRead?'<small>Standalone notes incomplete</small>':''}
                ${r.leadNote?'<p>Contact feedback · '+h(r.leadNote)+'</p>':''}
                <details data-id="${h(r.id)}" ${mode==='ncx'?'open':''}><summary>Activity history (${r.events.length})</summary>${timeline||'No matching activity retrieved.'}</details></div>`,
                `${stamp(r.latest?.follow)}<small>${r.overdue?'Check callback':''}</small>${!r.complete?'History incomplete':''}`];
        });
        const reasons=[...group(rows.filter(r=>r.junk).map(r=>({...r,disposition:r.latest?.reason||''})),'disposition')]
            .sort((a,b)=>b[1].length-a[1].length||a[0].localeCompare(b[0]));
        const opened=new Set([...body.querySelectorAll('details[open]')].map(d=>d.dataset.id));
        body.innerHTML=`<div class="li-controls"><b>Showing ${n} of ${leads.length} leads</b>${chips}
            <button class="btn btn-secondary" id="liAll">View All Leads</button></div><div class="li-summary">${[['Paid leads',n],['Applications',submitted],[googleOnly ? 'Google spend only' : partialSpend ? 'Spend (partial)' : 'Spend',money(total)],['Cost per lead',money(n && costBasis != null ? costBasis/n : null)],['Cost per application',money(submitted && costBasis != null ? costBasis/submitted : null)],['Outbound logs',calls(rows)]].map(([k,v])=>`<div>${k}<strong>${v}</strong></div>`).join('')}</div>
            <div class="li-charts">${chartView(charts)}</div>
            <p>Hover for counts and percentages. Select a slice or label to see matching leads. Each selection narrows the current view.</p>
            <div class="li-controls">${options.slice(1,7).map(([k,l,f])=>`<button class="btn btn-secondary" data-mode="${k}">${l} · ${rows.filter(f).length}</button>`).join('')}</div>
            <p>${count(rows,'complete')}/${n} activity histories complete · ${count(rows,'profile')}/${n} live profiles · ${count(rows,'notesRead')}/${n} note lists complete · ${eligible.length} eligible for the 24h measure. Only leads aged 24h with complete, timed histories enter that measure. Missing logs do not prove no call occurred.</p>
            ${n&&!calls(rows)?'<div class="li-alert">No outbound logs retrieved. Verify telephony coverage before evaluating response times. Feedback entries are counted separately.</div>':''}
            ${!n?'<div class="li-alert">No matching synced leads. Check filters and Sync Leads Now.</div>':''}
            ${count(rows,'complete')<n?'<div class="li-alert">Partial results. Counts show evidence retrieved so far. Refresh to retry missing histories.</div>':''}
            ${auditPanel(rows,options,reasons)}
            <h3>Programs and channels</h3>
            ${table('Program|Source|Leads|Within 24h|Calls|Connected leads|Junk|Submitted|Spend|Cost / app',metrics.map(({p,s,cost,subset:r})=>{
                const ready=r.filter(x=>x.eligible),apps=count(r,'submitted');
                return [h(p),s,r.length,fraction(count(ready,'timely'),ready.length),calls(r),fraction(count(r,'connected'),r.length),count(r,'junk'),fraction(apps,r.length),money(cost),money(apps&&cost!=null?cost/apps:null)];
            }))}
            <p>${isDsi
                ? 'Google and Meta spend include applicable GST. When Meta spend is unavailable, CPL and CPA use Google spend only.'
                : 'Google includes GST. Meta uses Ads Manager spend. Spend is unavailable for chart selections, author or campaign filters and when a platform fails to load.'}</p>
            <h3>Applications against season targets</h3>
            ${table('Program|Selected submissions|Season target|Share of target',programs.map(p=>{
                const a=rows.filter(r=>r.program===p&&r.submitted).length;
                return [h(p),a,data.targets[p]||'—',pct(a,data.targets[p])];
            }))}
            <div id="liList"><h3>All Leads · ${visible.length} of ${leads.length}</h3>
            <div class="li-actions">${chips}<button id="liBack" class="btn btn-secondary">Back to Dashboard</button>
            <button class="btn btn-secondary" data-clear>Clear All Filters</button>
            <button type="button" class="btn btn-secondary" id="liDetailed" style="margin-left:auto" title="Internal report with all 29 columns for the selected leads" ${visible.length&&!loading?'':'disabled'}>Download Detailed Audit</button></div>
            <div class="li-pick">
                <label>Graph<select id="liGraph">${[['all','All Leads'],...chartDefs.map(c=>[c.key,c.title]),['audit','Call Audit & Exceptions']].map(([k,l])=>`<option value="${k}" ${graph===k?'selected':''}>${h(l)}</option>`).join('')}</select></label>
                <label>Category<select id="liMode" ${graph==='all'?'disabled':''}>${categories.map(([k,l,n])=>`<option value="${h(k)}" ${category===k?'selected':''}>${h(l)} (${n})</option>`).join('')}</select></label>
                <button class="btn btn-primary" id="liExport" ${visible.length&&!loading?'':'disabled'}>Download Excel (${visible.length})</button>
            </div></div>
            <p>Junk review includes the stage, call status or latest feedback marked Junk. The timeline shows earlier reasons and follow-ups. NCX feedback is paired by time proximity only. Check that it refers to the same call. Recordings are not analysed.</p>
            ${table('LSQ · Created|Acquisition|Stage · Owner|Call evidence|Reason and remarks|Follow-up',details)}
            <h3>Counselling by latest feedback author</h3>
            ${table('Author|Leads|With notes or reasons|Check callback|Mismatch review|Missed inbound|Submitted',[...group(rows,'agent')].map(([a,r])=>[h(a),r.length,count(r,'hasNotes'),count(r,'overdue'),count(r,'mismatch'),r.flatMap(x=>x.callbacks).length,count(r,'submitted')]))}
            <h3>Campaign outcomes</h3>
            ${table('Campaign|Leads|Junk|Submitted',[...group(rows,'campaign')].map(([c,r])=>[h(c),r.length,count(r,'junk'),fraction(count(r,'submitted'),r.length)]))}
            <h3>Advertising and follow-up checks</h3>${tips.map(t=>`<p class="li-alert">${t}</p>`).join('')||'<p>Review application outcomes before changing budgets.</p>'}`;
        body.querySelectorAll('details[data-id]').forEach(d=>d.open=mode==='ncx'||opened.has(d.dataset.id));
        body.querySelectorAll('[data-mode]').forEach(el=>el.setAttribute('aria-pressed',String(el.dataset.mode===mode)));
        body.querySelectorAll('[data-reason]').forEach(el=>el.onclick=()=>showContacts(...reasons[Number(el.dataset.reason)]));
        wireCharts(charts,visible);
        const updateList=()=>{render();$('liList').scrollIntoView({block:'start'})};
        $('liGraph').onchange=e=>{
            if(e.target.value==='all')selection.clear();
            else if(e.target.value!=='audit')selection.delete(graph);
            graph=e.target.value;mode='all';updateList();
        };
        $('liMode').onchange=e=>{
            const value=e.target.value;
            if(graph==='audit')mode=value;
            else if(value==='all')selection.delete(graph);
            else selection.set(graph,value.slice(5));
            updateList();
        };
        body.querySelectorAll('[data-mode]').forEach(el=>el.onclick=()=>{
            graph='audit';mode=el.dataset.mode;render();$('liMode').scrollIntoView({block:'center'});
        });
    }
    async function refresh(){
        const gen=++generation;
        data=null;graph='all';loading=true;selection.clear();$('liTip').hidden=true;
        const active=()=>view.isConnected&&gen===generation&&selectedAccountId===account&&(isDsi ? dsiActiveTab : dsuActiveTab)==='intelligence';
        const start=$('liStart').value,end=$('liEnd').value;
        status.textContent='Loading paid leads and spend…';
        body.innerHTML=filters.innerHTML='';
        mode='all';
        try{
            const report=await api('GET',endpoint+'?start='+start+'&end='+end);
            if(!active())return;
            data={...report,start,end};
            filters.innerHTML=Object.entries(dimensions).map(([k,v])=>`<select aria-label="${v}" id="li_${k}"></select>`).join('');
            filters.onchange=render;
            render();
            const queue=[...data.leads].sort((a,b)=>Number(/^junk/i.test(b.stage))-Number(/^junk/i.test(a.stage)));
            const byId=new Map(queue.map(r=>[r.id,r]));
            for(let i=0;i<queue.length;i+=6){
                status.textContent=`Checking LSQ activity · ${i} of ${queue.length} processed`;
                let batch=[];
                try{batch=await api('POST',endpoint+'/history',{ids:queue.slice(i,i+6).map(r=>r.id)})}catch{}
                if(!active())return;
                for(const item of batch){
                    const row=byId.get(item.id);
                    if(row)Object.assign(row,item,{stage:item.stage||row.stage});
                }
                render();
            }
            loading=false;render();
            status.textContent=`${start} — ${end} · Report opened ${stamp(data.asOf)} IST · Synced leads with current LSQ activity`;
        }catch(e){if(active())status.textContent='Report unavailable. '+e.message}
    }
    $('liStart').onchange=$('liEnd').onchange=()=>$('liRange').value='custom';
    $('liRange').onchange=()=>{preset();if($('liRange').value!=='custom')refresh()};
    $('liRefresh').onclick=$('liApply').onclick=refresh;
    preset();
    await refresh();
}
