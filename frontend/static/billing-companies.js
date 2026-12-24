async function openCompanies() {
    try {
        const rows = await api('GET','/billing-companies');
        const dialog = document.createElement('dialog');
        dialog.style.cssText = 'margin:auto;padding:0;border:0;border-radius:16px;width:min(94vw,940px);max-height:92vh';
        dialog.setAttribute('aria-label','Billing companies');
        document.body.append(dialog);
        dialog.onclose = () => dialog.remove();
        companyList(dialog,rows,changes=>api('PUT','/billing-companies',changes));
        dialog.showModal();
    } catch (e) { toast(e.message,'error'); }
}

function companyList(host, rows, save) {
    const root = document.createElement('section');
    host.append(root);
    const ui = root.attachShadow({mode:'open'});
    ui.innerHTML = `<style>
    *{box-sizing:border-box}main{font:14px/1.45 "Segoe UI",sans-serif;color:#192c41;background:white}
    header,footer,article,.tools{display:flex;align-items:center;gap:14px;justify-content:space-between}
    header{padding:24px 26px 16px}h1{font-size:26px;letter-spacing:-.8px;margin:5px 0}
    p{color:#586a7c;margin:0}small{color:#07675d;font-weight:700;letter-spacing:1.7px}
    button,input,select{font:inherit;color:inherit;border:1px solid #ccd7df;border-radius:8px;background:white;padding:9px 13px}
    button,select{cursor:pointer}button:hover{background:#edf4f5}button:focus-visible,input:focus-visible,select:focus-visible{outline:3px solid #4089d7}
    .tools{padding:0 26px 16px;flex-wrap:wrap;gap:8px}input{flex:1;min-width:150px}
    article{padding:12px 26px;border-top:1px solid #e3e9ee}article:hover{background:#f7fafb}
    article div:first-child{overflow-wrap:anywhere}article p{font-size:12px;margin-top:2px}
    .choices{display:flex;gap:3px;background:#f0f4f7;border-radius:9px;padding:3px;flex-shrink:0}
    .choices button{font-size:13px;border:1px solid transparent;background:transparent;padding:7px 12px;font-weight:600;color:#536477}
    .choices button[aria-pressed=true]{color:white;background:#066c61}
    .choices button:first-child[aria-pressed=true]{background:white;color:#33465a;border-color:#d2dce4}
    .choices button:hover{border-color:#568883}em{color:#905310;font:600 11px "Segoe UI";background:#fff1dc;padding:3px 6px;border-radius:4px;margin-left:7px}
    footer{position:sticky;bottom:0;border-top:1px solid #dce4ea;background:#f9fbfd;padding:15px 26px;flex-wrap:wrap}
    #save{background:#075d54;color:white;font-weight:600}#save:disabled{opacity:.55}
    #bar{background:#e9eef2;height:4px}#progress{background:#0d9488;height:100%}
    #feedback{color:#805215;padding:0 26px}#feedback:not(:empty){padding-block:8px}
    @media(max-width:680px){article{align-items:stretch;flex-direction:column;gap:9px}article,header,.tools,footer{padding:12px}.choices button{flex:1;padding:8px 3px;font-size:12px}h1{font-size:22px}}
    </style><main><header><div><small>REVENUEOPS &nbsp; / &nbsp; CLIENTS</small>
    <h1>Billing companies</h1><p>Choose which company bills each client. Use Both for shared clients.</p></div>
    ${save?'<button id="close">Close</button>':''}</header>
    <div class="tools"><input type="search" placeholder="Find a client or legal name" aria-label="Search clients">
    <select aria-label="Filter by company"><option>All clients</option></select></div>
    <div id="bar"><div id="progress"></div></div><div id="list"></div>
    <footer><div><strong id="count" aria-live="polite"></strong><p id="note"></p></div>
    <div><button id="copy">Copy list</button> <button id="save">${save?'Save changes':'Download CSV'}</button></div></footer>
    <div role="status" id="feedback"></div></main>`;
    const el = s=>ui.querySelector(s);
    const options = ['Unassigned','CHLEAR','Sakha','Both'];
    const key = 'revenueops-company-review-v1';
    let draft = {};
    if (!save) {
        try { draft = JSON.parse(localStorage.getItem(key)||'{}'); } catch {}
    }
    const records = rows.map(r=>({...r, previous:r.company,
        company:!save && options.includes(draft[r.name]) ? draft[r.name] : r.company}));
    const filter = el('select'), search = el('input'), list = el('#list');
    options.forEach(name=>filter.add(new Option(name,name)));
    const changes = ()=>records.filter(r=>r.company!==r.previous).map(({id,previous,company})=>({id,previous,company}));
    function update(){
        const done = records.filter(r=>r.company!=='Unassigned').length;
        el('#count').textContent = done+' of '+records.length+' assigned';
        el('#progress').style.width = (100*done/(records.length||1))+'%';
        el('#note').textContent = save ? changes().length+' unsaved changes · Existing invoices stay unchanged.' : 'Local draft only · No changes to RevenueOps';
        if (save) el('#save').disabled = !changes().length;
        for(const opt of [...filter.options].slice(1)) opt.textContent = opt.value+' ('+records.filter(r=>r.company===opt.value).length+')';
    }
    function render(){
        list.replaceChildren();
        records.forEach(r=>{
            if(filter.selectedIndex && filter.value!==r.company) return;
            if(![r.name,r.legal].join(' ').toLowerCase().includes(search.value.toLowerCase().trim())) return;
            const item = document.createElement('article');
            item.innerHTML = '<div><strong></strong><p></p></div><div class="choices" role="group"></div>';
            item.querySelector('strong').textContent = r.name;
            item.querySelector('p').textContent = r.legal||'Legal name missing';
            if(r.status && r.status!=='active'){
                const badge = document.createElement('em');
                badge.textContent = r.status;
                item.querySelector('strong').after(badge);
            }
            const group = item.lastChild;
            group.setAttribute('aria-label',r.name);
            for(const name of options){
                const b = document.createElement('button');
                b.textContent = name;
                b.setAttribute('aria-pressed',name===r.company);
                b.onclick = ()=>{
                    r.company = name;
                    el('#feedback').textContent = '';
                    if(!save){
                        draft[r.name] = name;
                        try {localStorage.setItem(key,JSON.stringify(draft));}
                        catch {el('#feedback').textContent='Saving locally is unavailable. Download your choices before closing.';}
                    }
                    for(const other of group.children) other.setAttribute('aria-pressed',other===b);
                    if(filter.selectedIndex) render();
                    update();
                };
                group.append(b);
            }
            list.append(item);
        });
        if(!list.children.length) list.textContent='No matching clients';
    }
    filter.onchange = search.oninput = render;
    const table = ()=>[['Client','Billing company','Status','Legal name'],...records.map(r=>[r.name,r.company,r.status,r.legal||''])];
    el('#copy').onclick = async ()=>{
        const text = options.map(c=>c+' — '+records.filter(r=>r.company===c).map(r=>r.name).join(', ')).join('\n');
        try {await navigator.clipboard.writeText(text);el('#feedback').textContent='Copied all clients. Paste the list into chat.';}
        catch {window.prompt('Copy your assignments',text);}
    };
    if(save) {
        el('#close').onclick = ()=>host.close();
        host.oncancel = e=>{if(changes().length && !confirm('Discard unsaved assignments?')) e.preventDefault();};
        el('#close').onclick = ()=>{if(!changes().length || confirm('Discard unsaved assignments?')) host.close();};
        el('#save').onclick = async ()=>{
            const delta = changes();
            el('main').inert = true;
            try {
                await save(delta);
                records.forEach(r=>r.previous=r.company);
                update();
                el('#feedback').textContent='Assignments saved.';
            } catch(e){el('#feedback').textContent=e.message;}
            finally {el('main').inert=false;}
        };
    } else el('#save').onclick = ()=>{
        const csv = table().map(row=>row.map(v=>'"'+String(v).replaceAll('"','""')+'"').join(',')).join('\r\n');
        const a = document.createElement('a');
        a.href=URL.createObjectURL(new Blob(['\ufeff',csv],{type:'text/csv'}));
        a.download='Billing-companies.csv';
        a.click();
        setTimeout(()=>URL.revokeObjectURL(a.href),1000);
    };
    render();
    update();
}
