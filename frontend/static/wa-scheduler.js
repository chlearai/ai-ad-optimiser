// Shared across accounts. The sender PC pins each recipient and attachment set.
window.openWaSchedules = async function () {
    const box = document.createElement('dialog');
    box.id = 'waQueue';
    box.innerHTML = `<style>
    #waQueue{margin:auto;width:min(920px,94vw);max-height:88vh;border:none;border-radius:18px;
      background:var(--bg-card,#fff);color:inherit;padding:24px;box-shadow:0 16px 68px #08243e40}
    #waQueue::backdrop{background:#081d36a6}
    #waQueue header,#waQueue article,#waQueue nav{display:flex;align-items:center;gap:14px;flex-wrap:wrap}
    #waQueue header,#waQueue article{justify-content:space-between}
    #waQueue nav{margin:18px 0}
    #waQueue article{border-top:1px solid #94a3b844;padding:18px 0}
    #waQueue small,#waQueue summary{display:block;font-size:13px;line-height:1.7;color:var(--text-muted,#607087)}
    #waQueue summary{cursor:pointer;text-decoration:underline}
    #waQueue details{overflow-wrap:anywhere}
    #waQueue input,#waQueue select{background:var(--bg-card,#fff);color:inherit;border:1px solid #94a3b888;border-radius:8px;padding:9px}
    #waQueue strong{color:#0f766e;background:#d8f6ec;border-radius:6px;padding:5px 9px;font-size:13px;text-transform:capitalize}
    #waQueue .warn{background:#ffedd5;color:#9a3412}
    #waQueue aside{display:grid;gap:9px;justify-items:end}
    #waQueue section{max-width:100%;min-width:0}
    </style>
    <header><div><h2>WhatsApp Scheduler</h2><small>InsightDesk · Scheduled report deliveries · IST</small></div>
    <button class="btn btn-secondary" data-close>Close</button></header>
    <nav><select aria-label="Filter by account"><option value="">All accounts</option></select>
    <button class="btn btn-secondary" data-refresh>Refresh</button></nav>
    <p role="status">Loading deliveries…</p><main></main>
    <small>Cloud deliveries run on Railway. Local deliveries require the paired sender PC.
    Sent counts show WhatsApp bridge acceptance. Read receipts are separate.</small>`;
    document.body.append(box);
    box.onclose = () => box.remove();
    box.showModal();
    const q = s => box.querySelector(s);
    const status = q('[role=status]'), filter = q('select'), list = q('main');
    const date = t => new Date(t*1000).toLocaleString('en-IN',{timeZone:'Asia/Kolkata',
        day:'numeric',month:'short',year:'numeric',hour:'numeric',minute:'2-digit'});
    q('[data-close]').onclick = () => box.close();
    let jobs = [];
    function render() {
        list.replaceChildren();
        const shown = jobs.filter(j => !filter.value || String(j.accountId)===filter.value);
        status.textContent = shown.length ? '' : 'No report sets registered for this selection.';
        for (const j of shown) {
            const row = document.createElement('article');
            const ready = j.state==='ready' && !j.fixed;
            const cancel = j.state==='scheduled' && !j.fixed && j.due*1000>Date.now();
            const warn = ['review','Check sender','expired'].includes(j.state);
            row.innerHTML = `<section><b>${escapeHtml(j.account)} · ${escapeHtml(j.group)}</b>
             <small>${j.due?date(j.due)+' IST':'Awaiting a time'}${j.cloud?' · Railway · Mon–Sat · Monday includes both weekend days':j.fixed?' · Managed on sender PC':' · Local sender'}</small>
             <details><summary>${j.sent} of ${j.files.length} attachments sent</summary>
             ${j.files.map(f=>'<small>'+escapeHtml(f)+'</small>').join('')}</details></section>
             <aside><strong class="${warn?'warn':''}">${escapeHtml(j.state)}</strong>
             ${ready?'<input aria-label="Delivery time in IST" type="datetime-local">':''}
             ${ready||cancel?'<button class="btn btn-secondary">'+(cancel?'Cancel delivery':'Schedule')+'</button>':''}</aside>`;
            list.append(row);
            if (!(ready||cancel)) continue;
            const btn = row.querySelector('button');
            btn.onclick = async () => {
                const when = cancel?null:row.querySelector('input').value;
                if (!cancel&&!when) {status.textContent='Select a delivery date and time.';return;}
                if (!confirm((cancel?'Cancel delivery to ':'Schedule '+j.files.length+' attachments for '+
                    when.replace('T',' ')+' IST to ')+j.group+' ('+j.account+')?')) return;
                btn.disabled=true;
                try {
                    await api('POST','/wa-scheduler/'+encodeURIComponent(j.id)+'/schedule',{account_id:j.accountId,when});
                    await refresh();
                } catch(e) {status.textContent=e.message;btn.disabled=false;}
            };
        }
    }
    async function refresh() {
        try {
            jobs=await api('GET','/wa-scheduler');
            const previous=filter.value;
            filter.replaceChildren(new Option('All accounts',''));
            for(const [id,name] of new Map(jobs.map(j=>[j.accountId,j.account])))
                filter.add(new Option(name,id));
            filter.value=previous;
            render();
        } catch(e) {status.textContent=e.message;}
    }
    filter.onchange=render;
    q('[data-refresh]').onclick=refresh;
    await refresh();
};
