'use strict';
const $ = id => document.getElementById(id);
const esc = value => String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const money = n => Number(n).toLocaleString('en-IN',{style:'currency',currency:'INR'});
const day = () => new Intl.DateTimeFormat('sv-SE',{timeZone:'Asia/Kolkata'}).format(new Date());
const plus = (d,n) => new Date(Date.parse(d)+n*86400000).toISOString().slice(0,10);
const fmt = d=>d?new Date(d+'T00:00:00').toLocaleDateString('en-GB',{day:'numeric',month:'short',year:'numeric'}):'—';
const sum = (items,key)=>items.reduce((s,r)=>s+Math.round(100*(r[key]||0)),0)/100;
const issuers=['CHLEAR','Sakha'];
let data, page='Overview', scope='All companies', query='', client='', state='', timer;
const dialog=$('modal');
function toast(t){$('toast').textContent=t;clearTimeout(timer);timer=setTimeout(()=>$('toast').textContent='',5000)}
async function api(method,path,body){
    const res=await fetch('/api/revenueops'+path,{method,cache:'no-store',
        headers:{Authorization:'Bearer '+localStorage.getItem('adoptima_token'),'Content-Type':'application/json'},
        body:body?JSON.stringify(body):undefined});
    if(res.status===401){location.replace('/');throw Error('Sign in again');}
    if(res.status===403 && path==='/desk'){location.replace('/revenueops?classic=1');throw Error('Opening classic workspace');}
    const out=await res.json();
    if(!res.ok)throw Error(Array.isArray(out.detail)?out.detail.map(v=>v.loc.slice(1).join(' ')+' '+v.msg).join(', '):out.detail||'Request failed');
    return out;
}
const icons={
    Overview:'M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z',
    Invoices:'M5 3h14v18l-3-2-4 2-4-2-3 2z M9 8h6 M9 12h6',
    Payments:'M2 5h20v14H2z M2 10h20 M6 15h4',
    Clients:'M15 8a4 4 0 1 1-8 0 4 4 0 1 1 8 0 M3 21v-2q0-5 8-5t8 5v2',
    Renewals:'M4 11a8 8 0 0 1 15-3l1 2 M20 5v5h-5 M20 13a8 8 0 0 1-15 3l-1-2 M4 19v-5h5',
    Reports:'M4 20V9 M12 20V3 M20 20v-7',
    'Company settings':'M3 21h18 M5 21V4h10v17 M15 9h5v12 M9 8h2 M9 13h2'
};
const btn=(text,action,id='',cls='')=>`<button class="${cls}" data-do="${action}" data-id="${esc(id)}">${esc(text)}</button>`;
const badge=s=>`<span class="pill ${esc(s)}">${esc(s)}</span>`;
const opts=(pairs,v)=>pairs.map(([k,t])=>`<option value="${esc(k)}" ${String(k)===String(v)?'selected':''}>${esc(t)}</option>`).join('');
const table=(heads,rows,empty='No matching records')=>rows.length?`<div class="scroll"><table><thead><tr>${heads.map(h=>`<th class="${h.startsWith('#')?'num':''}">${h.replace(/^#/,'')}</th>`).join('')}</tr></thead><tbody>${rows.map(cells=>`<tr>${cells.map((c,i)=>`<td class="${heads[i].startsWith('#')?'num':''}">${c}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`:`<p class="empty">${empty}</p>`;
const metrics=items=>`<div class="metrics">${items.map(([label,value,cls])=>`<div class="card"><small>${label}</small><strong class="${cls||''}">${value}</strong></div>`).join('')}</div>`;
const selected=c=>scope==='All companies'||scope===c;
const visibleClients=()=>data.clients.filter(c=>selected(c.company)||c.company==='Both'&&issuers.includes(scope));
const status=i=>({cancelled:'Cancelled',credit_note_issued:'Credited',not_raised:'Draft',disputed:'Disputed'}[i.invoice_status]||
    (i.outstanding_amount<=0?'Paid':i.due_date&&i.due_date<day()?'Overdue':i.amount_received?'Partial':'Open'));
const posted=i=>!['Cancelled','Credited','Draft'].includes(status(i));
const all=()=>data.invoices.filter(i=>selected(i.company)&&(!client||i.client_id===+client));
const find=id=>data.invoices.find(i=>i.id===+id);
const matches=(...terms)=>terms.join(' ').toLowerCase().includes(query.toLowerCase().trim());
function go(p){page=p;query=client=state='';render()}
function render(){
    document.body.classList.toggle('sakha',scope==='Sakha');
    $('title').textContent=page;
    $('context').textContent=scope+'  /  INR';
    document.querySelector('nav').innerHTML=Object.entries(icons).map(([name,path])=>`<button data-do="go" data-id="${name}" class="${name===page?'on':''}" ${page===name?'aria-current="page"':''}><svg viewBox="0 0 24 24" stroke="currentColor" fill="none" stroke-width="1.7" stroke-linejoin="round" stroke-linecap="round" aria-hidden="true"><path d="${path}"/></svg>${name}</button>`).join('');
    $('actions').innerHTML=btn('Refresh','refresh')+(data.admin&&page==='Clients'?btn('Assign companies','assign'):'')+btn('+ New invoice','new','','primary');
    let html='';
    if(page==='Overview'){
        const invoices=all().filter(posted);
        const late=invoices.filter(i=>status(i)==='Overdue');
        const due=invoices.filter(i=>i.outstanding_amount>0).sort((a,b)=>(a.due_date||'9999').localeCompare(b.due_date||'9999'));
        const missing=issuers.filter(c=>selected(c)&&!data.profiles[c]);
        const unknown=data.invoices.filter(i=>!i.snapshot).length;
        if(missing.length)html+=`<div class="banner row"><div><b>Set up ${missing.join(' and ')}</b><p>Confirm the legal name, invoice prefix and payment details before billing.</p></div>${btn('Company settings','go','Company settings')}</div>`;
        html+=metrics([['Billed',money(sum(invoices,'invoice_amount'))],['Collected',money(sum(invoices,'amount_received')),'positive'],['Outstanding',money(sum(invoices,'outstanding_amount'))],['Overdue',money(sum(late,'outstanding_amount')),'late']]);
        if(unknown&&selected('Unassigned'))html+=`<p class="muted">${unknown} invoices have no recorded issuer. They appear under Unassigned and in consolidated totals only.</p>`;
        html+=`<div class="card"><div class="tools"><h2>Outstanding invoices</h2>${btn('View all invoices →','go','Invoices','text')}</div>${invoiceTable(due.slice(0,8))}</div>`+summary(invoices);
    }else if(page==='Company settings'){
        html=issuers.map(c=>{
            const p=data.profiles[c];
            return `<div class="card pad"><div class="row"><h2>${badge(c)} ${esc(p?.name||'Setup required')}</h2>${data.admin?btn(p?'Edit profile':'Set up company','profile',c):''}</div>
            <p class="muted">${p?esc(p.address)+' · Next invoice '+esc(number(p)):'An administrator must confirm the issuer details.'}</p></div>`;
        }).join('')+(data.admin?btn('Assign clients to companies','assign'):'');
    }else if(page==='Reports'){
        html=summary(all().filter(posted))+`<div class="card"><div class="tools"><h2>Monthly totals by invoice date</h2>${btn('Export ledger CSV','export')}</div>${totals(all().filter(posted),i=>i.invoice_date.slice(0,7))}</div>`;
    }else{
        html=`<div class="card"><div class="tools"><input type="search" id="search" aria-label="Search" placeholder="Search ${page.toLowerCase()}…" value="${esc(query)}">
        ${page!=='Clients'?`<select id="client" aria-label="Client">${opts([['','All clients'],...data.clients.filter(c=>allForScope(c.id)).map(c=>[c.id,c.name])],client)}</select>`:''}
        ${page==='Invoices'?`<select id="state" aria-label="Status">${opts([['','All statuses'],...['Open','Paid','Partial','Overdue','Draft','Disputed','Credited','Cancelled'].map(x=>[x,x])],state)}</select>`:''}
        ${page==='Clients'?'<a href="/revenueops?classic=1">Manage clients ↗</a>':''}</div><div id="results"></div></div>`;
    }
    $('content').innerHTML=html;
    if($('search')){
        $('search').oninput=e=>{query=e.target.value;results()};
        if($('client'))$('client').onchange=e=>{client=e.target.value;results()};
        if($('state'))$('state').onchange=e=>{state=e.target.value;results()};
        results();
    }
}
function allForScope(id){return data.invoices.some(i=>selected(i.company)&&i.client_id===id)||visibleClients().some(c=>c.id===id)}
function totals(items,key){
    return table(['Period or issuer','#Invoices','#Billed','#Collected','#Outstanding'],[...new Set(items.map(key))].sort().reverse().map(k=>{
        const group=items.filter(i=>key(i)===k);
        return [esc(k),group.length,...['invoice_amount','amount_received','outstanding_amount'].map(f=>money(sum(group,f)))];
    }));
}
function summary(items){return `<div class="card"><div class="tools"><h2>Company balances</h2>${btn('Export ledger CSV','export')}</div>${totals(items,i=>i.company)}</div>`}
function invoiceTable(items){
    return table(['Invoice','Client','Company','Due','#Total','#Balance','Status',''],items.map(i=>[
        btn(i.invoice_number,'view',i.id)+`<small>${fmt(i.invoice_date)}</small>`,esc(i.client_name),badge(i.company),fmt(i.due_date),
        money(i.invoice_amount),money(i.outstanding_amount),badge(status(i)),i.snapshot&&posted(i)&&i.outstanding_amount>0?btn('Record payment','pay',i.id):btn('View','view',i.id)
    ]),'No invoices in this view');
}
function results(){
    const bills=all().filter(i=>matches(i.client_name,i.invoice_number,i.company));
    let view;
    if(page==='Invoices')view=invoiceTable(bills.filter(i=>!state||status(i)===state));
    if(page==='Clients')view=table(['Client / legal name','Billing company','Status','#Outstanding',''],visibleClients().filter(c=>matches(c.name,c.legal)).map(c=>[
        `<b>${esc(c.name)}</b><small>${esc(c.legal||'Legal name missing')}</small>`,badge(c.company),badge(c.status),
        money(sum(all().filter(i=>posted(i)&&i.client_id===c.id),'outstanding_amount')),btn('Invoices →','account',c.id)
    ]));
    if(page==='Payments')view=table(['Date','Invoice','Client','Company','Method','Reference','#Amount'],data.payments.filter(p=>selected(p.company)&&(!client||find(p.invoice_id).client_id===+client)&&matches(p.reference,find(p.invoice_id).invoice_number,find(p.invoice_id).client_name)).sort((a,b)=>b.day.localeCompare(a.day)).map(p=>{
        const i=find(p.invoice_id);
        return [fmt(p.day),btn(i.invoice_number,'view',i.id),esc(i.client_name),badge(i.company),esc(p.mode?.replaceAll('_',' ')),esc(p.reference),money(p.amount)];
    }));
    if(page==='Renewals'){
        const renewed=new Set(data.invoices.map(i=>i.snapshot?.renewal_of));
        const pending=bills.filter(i=>i.snapshot?.monthly&&!renewed.has(i.id)).sort((a,b)=>a.snapshot.next_date.localeCompare(b.snapshot.next_date));
        view=table(['Next issue','Client','Company','Previous invoice','#Last total',''],pending.map(i=>[
            fmt(i.snapshot.next_date),esc(i.client_name),badge(i.company),btn(i.invoice_number,'view',i.id),money(i.invoice_amount),btn('Review renewal','repeat',i.id)
        ]),'Choose monthly renewal when creating an invoice to see the next billing date here.');
    }
    $('results').innerHTML=view;
}
function exportLedger(){
    const rows=[['Issuer','Client','Invoice','Issued','Due','Status','Billed INR','Collected INR','Outstanding INR'],
        ...all().map(i=>[i.company,i.client_name,i.invoice_number,i.invoice_date,i.due_date,status(i),i.invoice_amount,i.amount_received,i.outstanding_amount])];
    const csv=rows.map(r=>r.map(v=>'"'+String(v??'').replace(/^[\s]*[=+@-]/,m=>"'"+m).replaceAll('"','""')+'"').join(',')).join('\r\n');
    const a=document.createElement('a');a.href=URL.createObjectURL(new Blob(['\ufeff',csv],{type:'text/csv'}));
    a.download=scope+' ledger '+day()+'.csv';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000);
}
function field(label,key,value='',type='text',attrs=''){
    return `<label>${label}<input name="${key}" type="${type}" value="${esc(value)}" ${attrs}></label>`;
}
const select=(label,key,pairs,v)=>`<label>${label}<select name="${key}" required>${opts(pairs,v)}</select></label>`;
const note=(label,key,v='',required='')=>`<label class="span">${label}<textarea name="${key}" maxlength="600" rows="2" ${required}>${esc(v)}</textarea></label>`;
const number=p=>p.prefix+String(p.next_number).padStart(6,'0');
function show(title,html,submit,run){
    dialog.innerHTML=`<form id="entry"><header><h2 id="modalTitle">${esc(title)}</h2><button type="button" data-do="close" aria-label="Close">✕</button></header>
    <fieldset id="body">${html}</fieldset><footer><div id="error" role="alert"></div><div class="actions">
    ${submit?`<button type="button" data-do="close">Cancel</button><button class="primary" id="submit">${submit}</button>`:''}</div></footer></form>`;
    if(!dialog.open)dialog.showModal();
    dialog.scrollTop=0;
    const form=$('entry');
    form.onsubmit=async e=>{
        e.preventDefault();
        if(!run||form.inert)return;
        const values=Object.fromEntries(new FormData(form));
        form.inert=true;
        try{await run(values)}catch(err){if($('error'))$('error').textContent=err.message}
        finally{form.inert=false}
    };
    return form.elements;
}
function profile(c){
    const p=data.profiles[c]||{prefix:c==='Sakha'?'SK/':'CH/',next_number:1,version:0};
    show(c+' · Company settings',`<div class="pad grid">
    ${field('Registered business name','name',p.name,'text','required maxlength="160"')}
    ${field('GSTIN / tax ID','tax',p.tax)}
    ${note('Registered address','address',p.address,'required')}
    ${field('Invoice prefix','prefix',p.prefix,'text','required maxlength="8"')}
    ${field('Next sequence number','next_number',p.next_number,'number','min="1" max="99999999" required')}
    ${note('Payment instructions / bank details','bank',p.bank)}
    ${note('Billing contact','contact',p.contact)}
    <p class="muted span">Confirm these details before issuing invoices. Changes apply to future invoices only.</p></div>`,'Save profile',async v=>{
        await api('PUT','/desk/profiles/'+c,{...v,next_number:+v.next_number,version:p.version});
        dialog.close();await refresh();toast('Profile saved');
    });
}
function line(l={}){
    return `<div class="line">${field('Description','description',l.description,'text','required maxlength="180"')}
    ${field('Quantity','qty',l.qty??1,'number','min="1" max="100000" required')}
    ${field('Rate · INR','rate',l.paise?l.paise/100:'','number','min=".01" max="100000000" step=".01" required')}
    <button type="button" data-do="remove" aria-label="Remove line">−</button></div>`;
}
function readLines(){
    return [...document.querySelectorAll('.line')].map(r=>({
        description:r.querySelector('[name=description]').value,qty:+r.querySelector('[name=qty]').value,
        paise:Math.round(100*r.querySelector('[name=rate]').value)
    }));
}
function amounts(lines,bps){
    const base=lines.reduce((s,l)=>s+BigInt(l.qty||0)*BigInt(l.paise||0),0n);
    return {base:Number(base),tax_amount:Number((base*BigInt(bps||0)+5000n)/10000n)};
}
function newBill(c,previous){
    if(!issuers.includes(c)){
        show('Choose the invoice issuer',`<div class="pad grid">${issuers.map(x=>btn(x,'new',x,'primary')).join('')}</div>`);
        return;
    }
    const p=data.profiles[c];
    if(!p){
        show('Set up '+c,`<div class="pad"><p>Confirm the issuer details first.</p>${data.admin?btn('Company settings','profile',c):'Ask an administrator to set up this company.'}</div>`);return;
    }
    const available=data.clients.filter(a=>a.status==='active'&&[c,'Both'].includes(a.company));
    if(!available.length){
        show('Assign clients to '+c,`<div class="pad"><p>No active clients assigned yet.</p>${data.admin?btn('Assign companies','assign'):'Contact your administrator.'}</div>`);return;
    }
    const old=previous?.snapshot;
    const issued=old?.next_date||day();
    const key=crypto.randomUUID();
    const pricing=c==='Sakha'?[['company','Per company'],['user','Per user'],['service','Services']]:[['service','Services']];
    const f=show(c+' · New invoice',`<div class="pad" id="editor">
    <div class="banner row"><b>${esc(p.name)}</b><strong>${esc(number(p))}</strong></div>
    <div class="grid">${select('Client','client_id',[['','Choose client'],...available.map(a=>[a.id,a.name])],old?.client_id||client)}
    ${select('Pricing','pricing',pricing,old?.pricing)}
    ${field('Bill to · legal name','buyer','','text','required')}
    ${field('Client GSTIN / tax ID','tax')}
    ${note('Billing address','address')}
    ${field('Issue date','issued',issued,'date','required')}
    ${field('Due date','due',plus(issued,30),'date','required')}
    ${field('Billing period','period','','text','maxlength="80"')}
    ${field('GST rate (%)','gst',old?old.tax_bps/100:'','number','required min="0" max="100" step=".01" placeholder="Enter 0 if exempt"')}</div>
    <h3>Line items</h3><div id="lines">${(old?.lines||[{description:c==='Sakha'?'Sakha CRM':''}]).map(line).join('')}</div>
    <div class="row">${btn('+ Add item','add','','text')}<h2 id="total"></h2></div>
    ${note('Notes','notes',old?.notes)}
    <p style="margin-top:15px"><input type="checkbox" id="monthly" name="monthly" ${old?'checked':''}> <label style="display:inline" for="monthly">Review for monthly renewal</label></p>
    <small>Renewals require approval. Issuing saves a locked invoice without emailing the client.</small></div>
    <div id="review" hidden></div>`,'Review invoice',async v=>{
        const lines=readLines(),tax_bps=Math.round(100*v.gst);
        const bill={...v,company:c,client_id:+v.client_id,version:p.version,request_id:key,
            monthly:!!v.monthly,lines,tax_bps,renewal_of:previous?.id??null};
        for(const field of ['description','qty','rate','gst'])delete bill[field];
        if(v.due<v.issued)throw Error('Due date must follow or match issue date');
        if(!$('editor').hidden){
            $('review').innerHTML=paper({...bill,...amounts(lines,tax_bps),seller:p},number(p),true);
            $('editor').hidden=true;$('review').hidden=false;$('submit').textContent='Issue invoice';
            $('error').textContent='';dialog.scrollTop=0;return;
        }
        const result=await api('POST','/desk/issue',bill);
        dialog.close();
        if(await refresh()){viewInvoice(find(result.id));toast('Invoice issued');}
    });
    const totals=()=>{
        if(!document.querySelector('.line'))return;
        const lines=readLines();
        if(lines.some(l=>!Number.isSafeInteger(l.qty)||!Number.isSafeInteger(l.paise)))return;
        const {base,tax_amount}=amounts(lines,Math.round(100*f.gst.value));
        $('total').textContent=money((base+tax_amount)/100);
    };
    function setPricing(){
        const qty=document.querySelector('[name=qty]');
        qty.readOnly=f.pricing.value==='company';
        if(qty.readOnly)qty.value=1;
        qty.parentElement.firstChild.textContent=f.pricing.value==='user'?'Users':'Quantity';
        totals();
    }
    f.pricing.onchange=setPricing;
    f.client_id.onchange=()=>{
        const a=available.find(a=>a.id===+f.client_id.value);
        f.buyer.value=a?.legal||a?.name||'';f.tax.value=a?.tax||'';f.address.value=a?.address||'';
        if(f.issued.value)f.due.value=plus(f.issued.value,a?.days??30);
    };
    f.issued.onchange=()=>{if(f.issued.value)f.due.value=plus(f.issued.value,available.find(a=>a.id===+f.client_id.value)?.days??30)};
    f.client_id.onchange();
    if(old){f.buyer.value=old.buyer;f.tax.value=old.tax;f.address.value=old.address;}
    $('entry').oninput=totals;
    $('entry').onclick=e=>{
        const action=e.target.dataset.do;
        if(!['add','remove','back'].includes(action))return;
        e.preventDefault();
        if(action==='add'&&$('lines').children.length<40)$('lines').insertAdjacentHTML('beforeend',line());
        if(action==='remove'&&$('lines').children.length>1)e.target.closest('.line').remove();
        if(action==='back'){$('editor').hidden=false;$('review').hidden=true;$('submit').textContent='Review invoice';$('error').textContent='';}
        setPricing();
    };
    setPricing();
}
function paper(s,num,review=false){
    const p=s.seller;
    return `<div class="paper"><div class="row"><section><h2>${esc(p.name)}</h2>${esc([p.address,p.tax,p.contact].filter(Boolean).join('\n'))}</section>
    <div><h1>${review?'Preview':'Invoice'}</h1><b>${esc(num)}</b><p>${esc(s.company)}</p></div></div>
    <div class="row"><section><small>Bill to</small><b>${esc(s.buyer)}</b>${esc('\n'+[s.address,s.tax].filter(Boolean).join('\n'))}</section>
    <div>Issued ${fmt(s.issued)}<br>Due ${fmt(s.due)}<p>${esc(s.period)}</p></div></div>
    ${table(['Description','#Qty','#Rate','#Amount'],s.lines.map(l=>[esc(l.description),l.qty,money(l.paise/100),money(l.qty*l.paise/100)]))}
    <div class="sum">Subtotal &nbsp; ${money(s.base/100)}<br>GST (${s.tax_bps/100}%) &nbsp; ${money(s.tax_amount/100)}
    <h2>Total &nbsp; ${money((s.base+s.tax_amount)/100)}</h2></div>
    <section>${p.bank?'<b>Payment instructions</b>\n'+esc(p.bank):''}</section><p>${esc(s.notes)}</p>
    ${review?btn('← Edit invoice','back','','text'):''}</div>`;
}
function viewInvoice(i){
    const s=i.snapshot;
    const details=s?paper(s,i.invoice_number):`<div class="pad"><h2>${esc(i.client_name)}</h2>
        <p>${fmt(i.invoice_date)} · Unassigned issuer · ${money(i.invoice_amount)}</p>
        <p>${esc(i.remarks)}</p><a href="/revenueops?classic=1">Open classic workspace for original records →</a></div>`;
    const payments=data.payments.filter(p=>p.invoice_id===i.id);
    show(i.invoice_number,details+`<div class="pad"><div class="row"><h3>Balance ${money(i.outstanding_amount)}</h3>
    <div class="actions">${s?btn('Print / Save PDF','print',i.id):''}
    ${posted(i)&&i.outstanding_amount>0?btn('Copy reminder','remind',i.id)+(s?btn('Record payment','pay',i.id,'primary'):''):''}</div></div></div>`+
        (payments.length?table(['Date','Reference','#Payment'],payments.map(p=>[fmt(p.day),esc(p.reference),money(p.amount)])):''));
}
function pay(i){
    const key=crypto.randomUUID();
    show('Record payment · '+i.invoice_number,`<div class="pad"><div class="banner">${esc(i.company)} · ${esc(i.client_name)} · Balance ${money(i.outstanding_amount)}</div>
    <div class="grid">${field('Amount received · INR','amount',i.outstanding_amount,'number',`min=".01" step=".01" max="${i.outstanding_amount}" required`)}
    ${field('Date received','received',day(),'date',`required min="${esc(i.invoice_date)}" max="${day()}"`)}
    ${select('Method','mode',[['bank_transfer','Bank transfer'],['upi','UPI'],['cheque','Cheque'],['cash','Cash'],['other','Other']])}
    ${field('Payment reference','reference','','text','maxlength="120" required')}</div><p>This records a receipt in the ledger. No money is transferred.</p></div>`,'Save payment',async v=>{
        await api('POST','/desk/receipts',{invoice_id:i.id,company:i.company,request_id:key,
            paise:Math.round(v.amount*100),mode:v.mode,reference:v.reference,received:v.received});
        dialog.close();await refresh();toast('Payment recorded');
    });
}
async function refresh(){
    try{data=await api('GET','/desk');render();return true}
    catch(e){$('content').innerHTML=`<div class="card pad">${esc(e.message)} ${btn('Retry','refresh')}</div>`;return false}
}
function assign(){
    dialog.close();
    const host=document.createElement('dialog');
    host.setAttribute('aria-label','Assign billing companies');
    document.body.append(host);
    host.onclose=()=>host.remove();
    companyList(host,data.clients,async delta=>{
        await api('PUT','/billing-companies',delta);
        await refresh();
    });
    host.showModal();
}
$('scope').onchange=e=>{scope=e.target.value;go(page)};
document.addEventListener('click',async e=>{
    const b=e.target.closest('button[data-do]');
    if(!b)return;
    e.preventDefault();
    const {do:action,id}=b.dataset;
    const i=find(id);
    switch(action){
        case 'close':dialog.close();break;
        case 'go':go(id);break;
        case 'refresh':await refresh();break;
        case 'new':newBill(id||scope);break;
        case 'repeat':newBill(i.company,i);break;
        case 'assign':assign();break;
        case 'view':viewInvoice(i);break;
        case 'pay':pay(i);break;
        case 'profile':profile(id);break;
        case 'account':page='Invoices';client=id;state=query='';render();break;
        case 'export':exportLedger();break;
        case 'print':$('print').innerHTML=paper(i.snapshot,i.invoice_number);window.print();$('print').replaceChildren();break;
        case 'remind':{
            const message=`Hello ${i.client_name}, a balance of ${money(i.outstanding_amount)} remains on invoice ${i.invoice_number}${i.due_date?', due '+fmt(i.due_date):''}. Please share the payment reference if already settled. Thank you.`;
            try{await navigator.clipboard.writeText(message);b.textContent='Copied'}catch{prompt('Copy payment reminder',message)}
        }
    }
});
refresh();
