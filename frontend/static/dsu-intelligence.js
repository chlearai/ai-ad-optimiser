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
    const conflicts = new Map(), matched = new Set();
    for(const f of feedback){
        const near = calls.filter(e=>at(f)>=at(e)&&at(f)-at(e)<=900000)
            .sort((a,b)=>at(b)-at(a))[0];
        if(near) matched.add(near);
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
    const missingFeedback = row.complete && calls.some(e=>answered(e)&&!matched.has(e)&&now-at(e)>900000);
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
        calls,callbacks,short,conflicts,unsupported,interested,parent,transcripts,missingFeedback,mismatch,flags,
        answeredOut:outbound.filter(answered).length,
        hasNotes:!!(row.leadNote||events.some(e=>['Feedback','Note'].includes(e.kind)&&(e.note||e.reason))),
        agent:latest?.author || 'No feedback author',
        review:junk && !feedback.some(e=>e.reason||e.note) && !row.leadNote};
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

async function dsuIntelligence() {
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
    root.innerHTML = dsuTabBar() + `<section id="dsuLi">
      <style>
      #dsuLi{font-size:13px;line-height:1.5;color:var(--color-text-primary);min-width:0}
      #dsuLi header,#dsuLi .li-controls{display:flex;flex-wrap:wrap;align-items:center;gap:9px;margin:14px 0}
      #dsuLi header{justify-content:space-between}#dsuLi h2{font-size:22px;letter-spacing:-.6px}
      #dsuLi h3{font-size:15px;margin:21px 0 8px}
      #dsuLi p,#dsuLi small{color:var(--color-text-secondary);margin:6px 0;display:block}
      #dsuLi input,#dsuLi select,#dsuLi .li-ring,#dsuLi .li-scroll{border:1px solid var(--color-border);border-radius:10px;color:inherit;background:var(--color-bg-input);font:inherit}
      #dsuLi input,#dsuLi select{padding:7px;max-width:210px}
      #dsuLi .li-scroll{overflow:auto;max-height:500px}
      #dsuLi table{border-collapse:collapse;width:100%;font-size:12px;font-variant-numeric:tabular-nums}
      #dsuLi td,#dsuLi th{padding:11px;text-align:left;vertical-align:top;white-space:nowrap;border-bottom:1px solid var(--color-border);color:inherit}
      #dsuLi th{position:sticky;top:0;background:var(--color-bg-card);z-index:1}
      #dsuLi .li-wrap{white-space:normal;min-width:240px;max-width:440px;overflow-wrap:anywhere}
      #dsuLi .li-rings{display:grid;grid-template-columns:repeat(auto-fit,minmax(138px,1fr));gap:10px;margin:12px 0}
      #dsuLi .li-ring{cursor:pointer;padding:14px 3px;background:var(--color-bg-card)}
      #dsuLi .li-ring:hover,#dsuLi .li-ring:focus{border-color:#2588d8}
      #dsuLi .li-ring b{display:grid;place-items:center;margin:0 auto 9px;width:86px;height:86px;border-radius:50%;font-size:18px;background:radial-gradient(closest-side,var(--color-bg-card) 82%,transparent 83%),conic-gradient(var(--ink) var(--fill),var(--color-border) 0)}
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
      <header><div><h2>Lead Intelligence</h2><p>DSU · Paid leads by creation date · Current outcomes · IST</p></div>
      <button class="btn btn-primary" id="liRefresh">Refresh report</button></header>
      <div class="li-controls">
        <select id="liRange" aria-label="Period"><option value="inception">Season through yesterday</option><option value="today">Today</option><option value="yesterday">Yesterday</option><option value="last7">Last 7 days</option><option value="last30">Last 30 days</option><option value="custom">Custom dates</option></select>
        <input type="date" id="liStart" aria-label="From" min="${DSU_REPORT_INCEPTION}"> to
        <input type="date" id="liEnd" aria-label="Through" min="${DSU_REPORT_INCEPTION}">
        <button class="btn" id="liApply">Apply dates</button>
      </div><div id="liStatus" role="status"></div><div id="liFilters" class="li-controls"></div><div id="liBody"></div></section>`;
    const view=$('dsuLi'), body=$('liBody'), filters=$('liFilters'), status=$('liStatus');
    let generation=0, data, mode='all';
    const dimensions={program:'programs',source:'sources',campaign:'campaigns',agent:'feedback authors'};
    function preset() {
        const range={};
        computeDSUDateRange($('liRange').value,range);
        if(range.start) {
            $('liStart').value=range.start < DSU_REPORT_INCEPTION ? DSU_REPORT_INCEPTION : range.start;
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
                const batch=await api('POST','/reports/dsu/intelligence/contacts',{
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
            link.download='DSU-'+title.replace(/[^a-z0-9]+/gi,'-').slice(0,70)+'.csv';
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
    function render() {
        const leads=data.leads.map(r=>dsuEvidence(r, Date.parse(data.asOf)));
        for(const [key,label] of Object.entries(dimensions)){
            const el=$('li_'+key), prev=el.value;
            const names=[...group(leads,key).keys()].sort();
            el.innerHTML=`<option value="">All ${label}</option>`+names.map(n=>`<option value="${h(n)}">${h(n)}</option>`).join('');
            el.value=names.includes(prev)?prev:'';
        }
        const chosen=k=>$('li_'+k).value;
        const rows=leads.filter(r=>Object.keys(dimensions).every(k=>!chosen(k)||r[k]===chosen(k)));
        const n=rows.length, submitted=count(rows,'submitted'), eligible=rows.filter(r=>r.eligible);
        const sources=chosen('source')?[chosen('source')]:['Google','Meta'];
        const spend=(p,s)=>chosen('agent')||chosen('campaign')||!data.spend[s]?null:Number(data.spend[s][p]||0);
        const programs=chosen('program')?[chosen('program')]:[...new Set([...rows.map(r=>r.program),
            ...sources.flatMap(s=>Object.keys(data.spend[s]||{}))])];
        const metrics=[];
        for(const p of programs) for(const s of sources) {
            const subset=rows.filter(r=>r.source===s&&r.program===p), cost=spend(p,s);
            if(subset.length||cost) metrics.push({p,s,cost,subset});
        }
        const total=chosen('agent')||chosen('campaign')||sources.some(s=>!data.spend[s])?null:metrics.reduce((a,m)=>a+m.cost,0);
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
        const rings=options.slice(1,7).map(([key,label,test],i)=>{
            const a=rows.filter(test).length,b=key==='timely'?eligible.length:n;
            return `<button class="li-ring" data-mode="${key}" style="--ink:${['#12977d','#3286c6','#4077b0','#7361b6','#d96c46','#c9902c'][i]};--fill:${b?a*100/b:0}%"><b>${pct(a,b)}</b>${label}<small>${a} of ${b}</small></button>`;
        }).join('');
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
        const details=rows.filter(options.find(o=>o[0]===mode)[2]).map(r=>{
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
        body.innerHTML=`<div class="li-summary">${[['Paid leads',n],['Applications',submitted],['Spend',money(total)],['Cost per lead',money(n&&total!=null?total/n:null)],['Cost per application',money(submitted&&total!=null?total/submitted:null)],['Outbound logs',calls(rows)]].map(([k,v])=>`<div>${k}<strong>${v}</strong></div>`).join('')}</div>
            <div class="li-rings">${rings}</div>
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
            <p>Google includes GST. Meta uses Ads Manager spend. Spend is unavailable for author or campaign filters and when a platform fails to load.</p>
            <h3>Applications against season targets</h3>
            ${table('Program|Selected submissions|Season target|Share of target',programs.map(p=>{
                const a=rows.filter(r=>r.program===p&&r.submitted).length;
                return [h(p),a,data.targets[p]||'—',pct(a,data.targets[p])];
            }))}
            <h3>Lead review</h3><div class="li-controls"><select id="liMode" aria-label="Review queue">${options.map(([k,l,f])=>`<option value="${k}" ${mode===k?'selected':''}>${l} (${rows.filter(f).length})</option>`).join('')}</select></div>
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
        $('liMode').onchange=e=>{mode=e.target.value;render()};
        body.querySelectorAll('[data-mode]').forEach(el=>el.onclick=()=>{
            mode=el.dataset.mode;render();$('liMode').scrollIntoView({block:'center'});
        });
    }
    async function refresh(){
        const gen=++generation;
        const active=()=>view.isConnected&&gen===generation&&selectedAccountId===account&&dsuActiveTab==='intelligence';
        const start=$('liStart').value,end=$('liEnd').value;
        status.textContent='Loading paid leads and spend…';
        body.innerHTML=filters.innerHTML='';
        mode='all';
        try{
            const report=await api('GET','/reports/dsu/intelligence?start='+start+'&end='+end);
            if(!active())return;
            data=report;
            filters.innerHTML=Object.entries(dimensions).map(([k,v])=>`<select aria-label="${v}" id="li_${k}"></select>`).join('');
            filters.onchange=render;
            render();
            const queue=[...data.leads].sort((a,b)=>Number(/^junk/i.test(b.stage))-Number(/^junk/i.test(a.stage)));
            const byId=new Map(queue.map(r=>[r.id,r]));
            for(let i=0;i<queue.length;i+=6){
                status.textContent=`Checking LSQ activity · ${i} of ${queue.length} processed`;
                let batch=[];
                try{batch=await api('POST','/reports/dsu/intelligence/history',{ids:queue.slice(i,i+6).map(r=>r.id)})}catch{}
                if(!active())return;
                for(const item of batch){
                    const row=byId.get(item.id);
                    if(row)Object.assign(row,item,{stage:item.stage||row.stage});
                }
                render();
            }
            status.textContent=`${start} — ${end} · Report opened ${stamp(data.asOf)} IST · Synced leads with current LSQ activity`;
        }catch(e){if(active())status.textContent='Report unavailable. '+e.message}
    }
    $('liStart').onchange=$('liEnd').onchange=()=>$('liRange').value='custom';
    $('liRange').onchange=()=>{preset();if($('liRange').value!=='custom')refresh()};
    $('liRefresh').onclick=$('liApply').onclick=refresh;
    preset();
    await refresh();
}
