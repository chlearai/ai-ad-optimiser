function dsuEvidence(row, now) {
    const events = row.events || [];
    const feedback = events.filter(e => e.kind === 'Feedback');
    const outbound = events.filter(e => e.kind === 'Outbound');
    const latest = feedback[0];
    const junk = [row.stage, row.callStatus, latest?.outcome, latest?.status]
        .some(v => /^junk\b/i.test(v || ''));
    const start = Date.parse(row.created);
    const times = outbound.map(e => Date.parse(e.at)).filter(t => t >= start && t <= now);
    const timely = Math.min(...times) - start <= 86400000;
    const mature = now - start >= 86400000;
    const eligible = mature && row.complete && times.length === outbound.length;
    const connected = events.some(e => ['Outbound','Inbound'].includes(e.kind) &&
        /^(answered|connected|successfully connected)$/i.test(e.status));
    const due = Date.parse(latest?.follow);
    const overdue = !row.submitted && due < now && !events.some(e =>
        ['Outbound','Inbound'].includes(e.kind) && Date.parse(e.at) >= due);
    return {...row, events, junk, latest, feedback, outbound, connected, overdue, eligible, timely, mature,
        hasNotes: !!(row.leadNote || events.some(e => e.note || e.reason)),
        agent:latest?.author || 'No feedback author',
        review:junk && !feedback.some(e => e.reason || e.note) && !row.leadNote};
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
      </style>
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
            return [junk?label+' — review '+junk+' Junk dispositions before adjusting targeting.':'',
                    late?label+' — verify '+late+' missing or late first calls with counselling.':''].filter(Boolean);
        });
        const details=rows.filter(options.find(o=>o[0]===mode)[2]).map(r=>{
            const feedback=r.feedback.find(e=>/^junk\b/i.test(e.outcome||e.status)&&(e.reason||e.note))
                || r.feedback.find(e=>e.reason||e.note);
            const evidence=feedback||r.events.find(e=>e.note);
            const reason=feedback?.reason||feedback?.note||r.leadNote||evidence?.note;
            const timeline=r.events.map(e=>`<p><b>${stamp(e.at)} · ${h(e.kind)} · ${h(e.author)}</b><br>${h([e.status,e.outcome,e.reason,e.note].filter(Boolean).join(' · ')||'No remarks')}${e.follow?' · Next '+stamp(e.follow):''}</p>`).join('');
            return [`<a href="https://in21.leadsquared.com/LeadManagement/LeadDetails?LeadID=${encodeURIComponent(r.id)}" target="_blank" rel="noopener noreferrer">${h(r.id.slice(0,8))} ↗</a><small>${r.created?stamp(r.created):h(r.date)}</small>`,
                `${h(r.program)} · ${h(r.source)}<small class="li-wrap">${h(r.campaign)}</small>`,
                `${h(r.stage||'Unknown')}${r.junk?' · Junk review':''}<small>${h(r.application||'No application status')}</small><small>${h(r.owner||'Owner unavailable')}</small>`,
                `${r.outbound.length} outbound · ${r.feedback.length} feedback<small>${r.timely?'Within 24h':r.eligible?'No log within 24h':!r.mature&&r.created?'Window open':'Unverified'}</small>${h(r.latest?.outcome||r.latest?.status||r.callStatus||'')}`,
                `<div class="li-wrap"><strong>${h(reason||(!r.complete?'History incomplete':r.junk?'No reason found':'No remarks found'))}</strong>
                <small>${feedback?'Feedback · '+stamp(feedback.at)+' · '+h(feedback.author):reason?'Context only · verify disposition':''}</small>
                ${feedback?.reason && feedback?.note?'<p>'+h(feedback.note)+'</p>':''}
                ${!r.notesRead?'<small>Standalone notes incomplete</small>':''}
                ${r.leadNote?'<p>Contact feedback · '+h(r.leadNote)+'</p>':''}
                <details data-id="${h(r.id)}"><summary>Activity history (${r.events.length})</summary>${timeline||'No matching activity retrieved.'}</details></div>`,
                `${stamp(r.latest?.follow)}<small>${r.overdue?'Check callback':''}</small>${!r.complete?'History incomplete':''}`];
        });
        const opened=new Set([...body.querySelectorAll('details[open]')].map(d=>d.dataset.id));
        body.innerHTML=`<div class="li-summary">${[['Paid leads',n],['Applications',submitted],['Spend',money(total)],['Cost per lead',money(n&&total!=null?total/n:null)],['Cost per application',money(submitted&&total!=null?total/submitted:null)],['Outbound logs',calls(rows)]].map(([k,v])=>`<div>${k}<strong>${v}</strong></div>`).join('')}</div>
            <div class="li-rings">${rings}</div>
            <p>${count(rows,'complete')}/${n} activity histories complete · ${count(rows,'profile')}/${n} live profiles · ${count(rows,'notesRead')}/${n} note lists complete · ${eligible.length} eligible for the 24h measure. Only leads aged 24h with complete, timed histories enter that measure. Missing logs do not prove no call occurred.</p>
            ${n&&!calls(rows)?'<div class="li-alert">No outbound logs retrieved. Verify telephony coverage before evaluating response times. Feedback entries are counted separately.</div>':''}
            ${!n?'<div class="li-alert">No matching synced leads. Check filters and Sync Leads Now.</div>':''}
            ${count(rows,'complete')<n?'<div class="li-alert">Partial results. Counts show evidence retrieved so far. Refresh to retry missing histories.</div>':''}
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
            <p>Junk review includes the stage, call status or latest feedback marked Junk. A Junk remark takes priority, then the most recent available feedback. Check the timeline before attributing a decision. Follow-up flags use the latest feedback date and later call logs. Recordings are not analysed.</p>
            ${table('LSQ · Created|Acquisition|Stage · Owner|Call evidence|Reason and remarks|Follow-up',details)}
            <h3>Counselling by latest feedback author</h3>
            ${table('Author|Leads|With notes or reasons|Check callback|Submitted',[...group(rows,'agent')].map(([a,r])=>[h(a),r.length,count(r,'hasNotes'),count(r,'overdue'),count(r,'submitted')]))}
            <h3>Campaign outcomes</h3>
            ${table('Campaign|Leads|Junk|Submitted',[...group(rows,'campaign')].map(([c,r])=>[h(c),r.length,count(r,'junk'),fraction(count(r,'submitted'),r.length)]))}
            <h3>Advertising and follow-up checks</h3>${tips.map(t=>`<p class="li-alert">${t}</p>`).join('')||'<p>Review application outcomes before changing budgets.</p>'}`;
        body.querySelectorAll('details').forEach(d=>d.open=opened.has(d.dataset.id));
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
