"""Read-only DSU reports. No student exports are written to the filesystem."""
import math
import re
import os
import hashlib
import json
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from io import BytesIO
from urllib.parse import urlparse

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from PIL import Image, ImageDraw, ImageFont

IST = timezone(timedelta(hours=5, minutes=30))
START = "2026-12-02"


class Blocked(ValueError):
    """Only constant operator-safe reasons may be returned to the UI."""


def require(ok, reason="Report validation failed"):
    if not ok:
        raise Blocked(reason)


@dataclass
class Bundle:
    files: list
    metrics: dict
    review: list
    evidence: str


def fingerprint(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, default=str, allow_nan=False).encode()).hexdigest()


@lru_cache(maxsize=128)
def face(size, bold=False):
    if os.name == 'nt':
        return ImageFont.truetype('segoeuib.ttf' if bold else 'segoeui.ttf', size)
    return ImageFont.truetype('DejaVuSans' + ('-Bold' if bold else '') + '.ttf', size)


def rupees(x):
    s = str(round(x))
    parts = [s[-3:]]
    s = s[:-3]
    while s:
        parts.insert(0, s[-2:])
        s = s[:-2]
    return '₹' + ','.join(parts)


def summary(rows, key='leads'):
    fields = [key, 'google_'+key, 'meta_'+key, 'google_spend', 'meta_spend', 'spend']
    for r in rows:
        require(not r.get('meta_error') and all(isinstance(r.get(k), (int, float)) and
                math.isfinite(r[k]) and r[k] >= 0 for k in fields), "Channel data incomplete")
        require(r[key] == r['google_'+key] + r['meta_'+key] and
                abs(r['spend'] - r['google_spend'] - r['meta_spend']) <= (1 if key=='submitted' else .01),
                "Channel totals disagree")
    totals = {k: sum(r[k] for r in rows) for k in fields}
    totals['course'] = 'TOTAL'
    totals['cpl' if key == 'leads' else 'cpa'] = round(totals['spend']/totals[key]) if totals[key] else None
    return totals


def table(title, rows, applications=False):
    fields = (['course','submitted','google_submitted','meta_submitted','cpa'] if applications
              else ['course','meta_leads','google_leads','leads','cpl']) + ['google_spend','meta_spend','spend']
    headers = (['COURSE','SUBMITTED APPLS.','GOOGLE APPLS.','META APPLS.','CPA'] if applications
               else ['COURSE','META LEADS','GOOGLE LEADS','TOTAL LEADS','CPL']) + ['GOOGLE SPEND','META SPEND','TOTAL SPEND']
    widths = [367,248,225,204,160,225,200,218]
    height = 61
    img = Image.new('RGB', (sum(widths), height*(len(rows)+1+bool(title))), 'white')
    draw = ImageDraw.Draw(img)

    def cell(x,y,w,value,bold=False,color='#14283e',right=False):
        size = 25 if bold else 27
        while size>14 and draw.textlength(str(value),font=face(size,bold))>w-22:
            size -= 1
        require(draw.textlength(str(value),font=face(size,bold))<=w-22, "Course label exceeds report width")
        draw.text((x+w-13 if right else x+13,y+height//2),str(value),fill=color,font=face(size,bold),anchor='rm' if right else 'lm')

    if title:
        cell(0,0,img.width,title,True,'#244781')
    for i,r in enumerate([None]+rows):
        y = (i+bool(title))*height
        total = isinstance(r,dict) and 'TOTAL' in r['course'].upper()
        fill = '#dce9ff' if not i else '#f4f4f3' if isinstance(r,str) else '#e5edf7' if total else 'white'
        draw.rectangle([0,y,img.width,y+height-1], fill=fill)
        draw.line((0,y+height-1,img.width,y+height-1),fill='#d6dfe9')
        if isinstance(r,str):
            cell(0,y,img.width,r,True)
            continue
        x = 0
        for j,(f,w) in enumerate(zip(fields,widths)):
            val = headers[j] if not i else r[f]
            if i and j>=4:
                val = '—' if j==4 and not r['submitted' if applications else 'leads'] else rupees(val)
            cell(x,y,w,val,not i or total,'#244781' if not i else '#14283e',j>0)
            x += w
    buf = BytesIO()
    img.save(buf,format='PNG')
    return buf.getvalue()


def performance(daily, cumulative, apps):
    files, metrics = [], {}
    end = max(daily)
    stamp = end.strftime('%d-%b-%Y')
    for day,rows in sorted(daily.items()):
        totals = summary(rows)
        metrics = dict(totals, courses=rows, day=str(day))
        files.append((day.strftime('DSU_Daily_%d-%b-%Y.png'),table(day.strftime('%d %B %Y').upper(),rows+[totals])))
    total = summary(cumulative)
    files.append(('DSU_Cumulative_'+stamp+'.png',table('02 DECEMBER 2026 – '+end.strftime('%d %B %Y').upper(), cumulative+[total])))
    require(not apps.get('meta_error'), "Meta spend unavailable")
    rows, raw = [], []
    for campus, label in [('campus4','CAMPUS – 4 PROGRAMMES'),('campus3','CAMPUS – 3 PROGRAMMES'),('other','OTHER PROGRAMMES')]:
        courses = apps[campus+'_rows']
        if not courses and campus=='other':
            continue
        raw.extend(courses)
        rows.extend([label,*courses])
        if campus!='other':
            subtotal = apps[campus+'_total']
            require(summary(courses,'submitted')['submitted']==subtotal['submitted'])
            rows.append(subtotal)
    grand = apps['grand_total']
    sums = summary(raw,'submitted')
    summary([grand],'submitted')
    for key in ('submitted','google_submitted','meta_submitted'):
        require(grand[key]==sums[key], "Application totals disagree")
    for key in ('spend','google_spend','meta_spend'):
        require(abs(sums[key]-grand[key]) <= (1+len(raw))*.5 and round(total[key])==grand[key],
                "Application and performance spend disagree")
    files.append(('DSU_Applications_'+stamp+'.png',table('',rows+[grand],True)))
    metrics.update(cumulative=total, applications=grand)
    return Bundle(files,metrics,[],fingerprint([[(str(k),v) for k,v in daily.items()],cumulative,apps]))


NAVY='112F49'
AGE=['24–48 hours','48–72 hours','Over 72 hours']
TINT=['FFE9C0','FFD5D0','8B1935']
def band(ms):
    return 0 if ms<48*3600000 else 1 if ms<=72*3600000 else 2

def excel(file, title, headers, widths, rows, bands=None):
    book=Workbook()
    s=book.active
    s.title=title
    s.sheet_view.showGridLines=False
    s.freeze_panes='C2'
    for i,w in enumerate(widths,1):
        s.column_dimensions[get_column_letter(i)].width=w
    for i,values in enumerate([headers]+rows,1):
        require(len(values)==len(widths))
        lines=1
        for j,v in enumerate(values,1):
            c=s.cell(i,j)
            if v in ('',None):v='Not recorded'
            if isinstance(v,str):
                c.value=ILLEGAL_CHARACTERS_RE.sub('',v)
                c.data_type='s'
                lines=max(lines,sum(max(1,math.ceil(len(p)/(widths[j-1]-4))) for p in v.splitlines()))
            else:
                c.value=v
                if isinstance(v,datetime):c.number_format='dd mmm yyyy hh:mm'
                if isinstance(v,timedelta):c.number_format='[hh]:mm:ss'
            bg=NAVY if i==1 else ('EFF5F8' if i%2==0 else 'FFFFFF')
            if i>1 and j==len(values):bg='FFF0D9'
            if i>1 and j==2 and bands is None:
                bg={'Confirmed':'FFD9DB','Clarification':'FFE7B2','Supported':'C9EEE3','Partial':'FFE7B2','Unverified':'FFE0D6'}.get(v,bg)
            if i>1 and bands is not None and j==9:bg=TINT[bands[i-2]]
            c.fill=PatternFill('solid',fgColor=bg)
            c.font=Font(name='Calibri',size=11,bold=i==1 or j==9 and bands is not None,color='FFFFFF' if bg in (NAVY,TINT[-1]) else NAVY)
            c.alignment=Alignment(vertical='center',wrap_text=True)
        s.row_dimensions[i].height=min(405,max(38,lines*17+12))
    s.auto_filter.ref=s.dimensions
    s.sheet_properties.pageSetUpPr.fitToPage=True
    s.page_setup.orientation='landscape'
    s.page_setup.fitToWidth=1
    s.page_setup.fitToHeight=0
    s.print_title_rows='1:1'
    book.save(file)
    check=load_workbook(file)
    ws=check.active
    require(ws.max_row==len(rows)+1 and ws.max_column==len(headers))
    require(not any(c.data_type=='f' for line in ws for c in line))
    for i,row in enumerate(rows,2):
        require([c.value for c in ws[i][:4]]==[v or 'Not recorded' for v in row[:4]])
    check.close()


def draw_verified(path,now,end,total,bands,totals,counts,overlap,irrelevant=None):
    extra=116 if irrelevant is not None else 0
    w,h=1080,1530+extra
    image=Image.new('RGB',(w,h),'#EFF4F8')
    d=ImageDraw.Draw(image)
    def text(x,y,t,size=31,color='#16334B',bold=False,right=False,limit=970):
        while True:
            font=face(size,bold)
            if d.textlength(str(t),font=font)<=limit:break
            size-=1
        require(size>=20)
        d.text((x,y),str(t),fill=color,font=font,anchor='rm' if right else 'lm')
    d.rectangle((0,0,w,220),fill='#112F49')
    text(55,48,'DSU   /   InsightDesk',29,'#81E3D7',True)
    text(1025,48,now.strftime('%d %b %Y  ·  %H:%M IST'),26,'white',False,True)
    text(55,114,'Daily lead exceptions',59,'white',True)
    text(55,183,f'{total} paid leads created 2 Dec 2026 – '+datetime.fromisoformat(end).strftime('%d %b %Y'),29,'#D3E2EF')
    def panel(y,bottom,title,count,color):
        d.rounded_rectangle((40,y,1040,bottom),radius=28,fill='white')
        d.rounded_rectangle((70,y+43,81,y+88),radius=5,fill=color)
        text(101,y+63,title,39,bold=True,limit=885)
        text(73,y+156,count,92,color,True,limit=395)
        text(1000,y+161,f'{(count/total if total else 0):.1%} of paid leads',33,color,True,True)
    def line(y,label,value,color='#173753'):
        d.line((78,y-32,1000,y-32),'#e1e9ef',2)
        text(80,y,label,30,color,limit=780)
        text(995,y,value,34,color,True,True,limit=125)
    panel(245,556,'No outbound attempt after 24 hours',len(bands),'#B52D46')
    for i,label in enumerate(AGE):
        x=70+i*315
        d.rounded_rectangle((x,454,x+302,532),radius=15,fill='#'+TINT[i])
        c='white' if i==2 else '#582433'
        text(x+16,492,label,26,c,True,limit=195)
        text(x+284,492,bands.count(i),38,c,True,True,limit=70)
    panel(580,938,'Dispositions for review',totals.total(),'#AA4B0B')
    line(818,'Confirmed contact-status discrepancies',totals['Confirmed'],'#AD3347')
    line(885,'Supporting evidence needed',totals['Clarification'],'#95500A')
    panel(962,1380+extra,'Leads marked Junk',counts.total(),'#146B70')
    line(1200,'Recorded reason supported',counts['Supported'])
    line(1266,'Reason partly supported',counts['Partial'])
    line(1332,'Specific reason unverified',counts['Unverified'])
    if irrelevant is not None:
        n = counts.total()
        require(0 <= irrelevant <= n and n > 0)
        label = str(irrelevant) if irrelevant else 'none'
        text(80,1405,f"Of the {n} {'lead' if n==1 else 'leads'} marked as Junk by DSU, {label} could be confirmed",29,'#146B70',True,limit=925)
        text(80,1450,'as irrelevant based on the call recordings and LSQ activity history.',29,'#146B70',True,limit=925)
    text(55,1428+extra,f'Leads in both the disposition and Junk lists: {overlap}. Counts overlap.',26,'#405971')
    text(55,1480+extra,'Source · LSQ activity. Unverified findings require supporting evidence.',24,'#405971')
    image.save(path, format="PNG")
    Image.open(path).verify()




def instant(value):
    try:
        dt = datetime.fromisoformat(value)
        require(dt.tzinfo is not None, 'Missing time zone in lead evidence')
        return dt.astimezone(IST)
    except (TypeError,ValueError):
        raise Blocked("Invalid date in lead history") from None


def case_signature(lead):
    return fingerprint({k: lead.get(k) for k in (
        'id','stage','callStatus','events','program','source','created','submitted','leadNote')})


def exceptions(leads, now, assessments=None):
    """Match DSU feedback to its most recent preceding call within 15 minutes."""
    require(len({l['id'] for l in leads}) == len(leads), "Duplicate paid leads")
    review, late, reviews, junk, bands = [], [], [], [], []
    relevance = []
    overlap = 0
    used = {}
    for lead in leads:
        created = instant(lead['created'])
        require(lead.get('profile') and lead.get('complete') and lead.get('stage') and
                lead.get('notesRead') and START<=lead['date']<str(now.date()) and created<=now,
                "Incomplete LeadSquared profile or activity history")
        events = sorted((e for e in lead['events'] if e['kind'] in
                         ('Outbound','Inbound','Feedback','Stage','Transcript','Quality')),
                        key=lambda e: instant(e['at']), reverse=True)
        calls = [e for e in events if e['kind'] in ('Outbound','Inbound')]
        outbound = [e for e in calls if e['kind']=='Outbound']
        require(all(created<=instant(c['at']) for c in calls), "Call predates lead creation")
        feedback = [e for e in events if e['kind']=='Feedback']
        latest = feedback[0] if feedback else {}
        is_junk = any(re.match(r'^junk\b',v or '',re.I) for v in
                      (lead['stage'],lead.get('callStatus'),latest.get('outcome'),latest.get('status')))
        close = next((e for e in events if e['kind']=='Stage' and e.get('outcome','').lower()=='junk'),None)
        before = [e for e in calls if not close or instant(e['at'])<=instant(close['at'])]
        def answered(e):
            return e.get('status','').lower() in ('answered','connected','successfully connected')
        def duration(logs):
            values = [c.get('seconds') for c in logs if answered(c)]
            return timedelta(seconds=sum(values)) if all(isinstance(s,int) and s>=0 for s in values) else None
        def describe(items):
            return '\n'.join(instant(e['at']).strftime('%d %b %H:%M')+' · '+(e.get('status') or 'Unknown')+
                             (' / '+e['outcome'] if e.get('outcome') else '') for e in items)
        flags = []
        if is_junk:
            if not any(c['kind']=='Outbound' for c in before):
                flags.append('Junk before an outbound attempt')
            if not any(answered(c) for c in before):
                flags.append('No answered call before closure')
            else:
                flags.append('Call evidence requires verification')
        for f in feedback:
            t = instant(f['at'])
            near = next((c for c in calls if 0<=(t-instant(c['at'])).total_seconds()<=900),None)
            outcome = f.get('outcome') or f.get('reason')
            no_answer = re.search(r'no answer|not connected|not ?answered|unreachable|busy',f.get('status',''),re.I)
            if no_answer and near and answered(near):
                flags.append('Answered log with no-answer feedback')
            elif no_answer and outcome:
                flags.append('No-answer status with an outcome')
            elif near and outcome and re.fullmatch(r'missed|not ?answered|no answer|ringing no answer|busy|unanswered',near.get('status',''),re.I):
                flags.append('Missed call with a recorded outcome')
            if outcome and not any(instant(c['at'])<=t for c in outbound):
                flags.append('Disposition before first outbound attempt')
        age = now-created
        overdue = age>timedelta(hours=24) and not outbound
        if not (flags or overdue or is_junk):
            continue
        contact = lead.get('contact') or {}
        require(contact.get('name') and (contact.get('mobile') or contact.get('email')), "Missing student contact in LeadSquared")
        who = [contact['name'],contact.get('mobile'),contact.get('email'),lead['program'],lead['source']]
        owner = lead.get('owner')
        if overdue:
            i = band(age.total_seconds()*1000)
            bands.append(i)
            late.append([len(late)+1,*who,created.replace(tzinfo=None),owner,timedelta(seconds=int(age.total_seconds())),
                         lead['stage'],AGE[i]+' • No outbound attempt logged in LSQ.'])
        if not flags:
            continue
        why = ' · '.join(dict.fromkeys(flags))
        result = 'Clarification'
        audio = 'Unverified'
        finding = 'No verified recording. Do not infer intent.'
        transcript = next((e.get('note') for e in events if e['kind']=='Transcript' and e.get('note')),None)
        if transcript:
            finding = 'Transcript available. Recording unverified.'
        reason = next((f['reason'] for f in feedback if f.get('reason') and
                       (not close or instant(f['at'])<=instant(close['at']))),None)
        signature = case_signature(lead)
        assessed = (assessments or {}).get(signature)
        if assessed:
            used[signature]=assessed
            result,audio=assessed['outcome'],assessed['support']
            finding='Owner reviewed · '+assessed['reference']
        else:
            review.append(dict(ref=fingerprint(lead['id'])[:10], signature=signature, course=lead['program'], reason=why,
                               junk=lead['stage'].lower()=='junk',calls=len(calls),
                               answered=sum(map(answered,calls)), transcript=bool(transcript)))
        if result!='Exclude':
            reviews.append([len(reviews)+1,result,*who,owner,lead['stage'],why,describe(before),finding,
                            len(outbound),sum(map(answered,calls)),duration(calls),describe(calls),describe(feedback),reason])
        if lead['stage'].lower()=='junk':
            relevance.append((assessed or {}).get('relevance'))
            overlap += int(result!='Exclude')
            prior = any(e.get('outcome','').lower()=='interested' and
                        (not close or instant(e['at'])<=instant(close['at'])) for e in feedback)
            junk.append([len(junk)+1,audio,*who,owner,reason,finding,
                         instant(close['at']).replace(tzinfo=None) if close else None,describe(before),
                         finding,why,sum(e['kind']=='Outbound' for e in before),sum(map(answered,before)),
                         duration(before),'Yes' if prior else 'No','No' if result=='Exclude' else result])
    buffers = [BytesIO() for _ in range(4)]
    names = ['Daily_Escalation','Unattempted_Above_24Hrs','Disposition_Review','Junk_Analysis']
    stamp = now.strftime('%d-%b-%Y')
    end = str(now.date()-timedelta(days=1))
    draw_verified(buffers[0],now,end,len(leads),bands,Counter(r[1] for r in reviews),Counter(r[1] for r in junk),overlap,
                  relevance.count('Irrelevant') if relevance and all(
                      v in ('Irrelevant','Not confirmed') for v in relevance) else None)
    widths = [10,27,20,36,21,18]
    base = 'Sl No.|Student name|Mobile number|Email ID|Course|Lead source'
    excel(buffers[1],'Over 24 hours',(base+'|Lead created · IST|Lead owner|Hours elapsed|Current stage|Audit observation').split('|'),widths+[24,26,19,24,43],late,bands)
    excel(buffers[2],'Disposition review',('Sl No.|Finding|Student name|Mobile number|Email ID|Course|Lead source|Lead owner|LSQ stage|Recording audit|Evidence · IST and audio offset|Audio coverage|Outbound attempts|Connected logs|Logged talk time|Call logs · IST|LSQ feedback · IST|Reason').split('|'),[10,21]+widths[1:]+[25,23,63,34,38,21,18,21,44,46,34],reviews)
    excel(buffers[3],'Junk analysis','Sl No.|Reason evidence|Student name|Mobile number|Email ID|Course|Lead source|Lead owner|LSQ reason|Evidence for reason|Marked Junk · IST|Call reviewed · IST|Audio coverage|What the recording shows|Attempts by closure|Answered by closure|Logged talk by closure|Prior interest logged|Disposition review'.split('|'),[10,23]+widths[1:]+[25,36,55,24,34,38,58,21,22,25,22,24],junk)
    files = [('DSU_'+name+'_'+stamp+('.xlsx' if i else '.png'),buffers[i].getvalue()) for i,name in enumerate(names)]
    metrics = dict(paid=len(leads),late=len(late),review=len(reviews),junk=len(junk),overlap=overlap,bands=[bands.count(i) for i in range(3)])
    return Bundle(files,metrics,review,fingerprint([leads,metrics,used]))


def verify_mirror(paid,live,stamp,now):
    require(stamp and 0<=now.timestamp()-stamp<7200 and datetime.fromtimestamp(stamp,IST).date()==now.date(),
            'A successful LeadSquared sync from the past two hours is required.')
    ids = {item['id'] for item in paid}
    require(len(ids)==len(paid) and ids==set(live) and
            all(all(item[k]==live[item['id']][k] for k in ('program','source','date','created','submitted'))
                for item in paid),'InsightDesk and LeadSquared differ. Refresh the mirror.')


def cohort(db, account, day):
    """Verify a complete read independently. Mirror timestamps alone do not prove coverage."""
    from types import SimpleNamespace
    import requests
    from backend.db.models import LeadSquaredLead
    from backend.services.wa_dsu import Check
    from backend.services import dsu_intelligence as intel, lsq_mirror as mirror
    end = str(day-timedelta(days=1))
    key, secret, base = mirror._get_lsq_credentials(account)
    require(key and secret and base and urlparse(base).scheme=='https' and
            (urlparse(base).hostname or '').endswith('.leadsquared.com'), "LeadSquared is unavailable")
    seen, live = set(), {}
    with requests.Session() as session:
        session.headers.update({'x-LSQ-AccessKey':key,'x-LSQ-SecretKey':secret})
        for page in range(1,301):
            # LeadSquared stores CreatedOn in UTC. Read [season midnight, today midnight) IST.
            start_utc = str(date.fromisoformat(START)-timedelta(days=1))+' 18:30:00'
            query = dict(Parameter=dict(LookupName='CreatedOn',LookupValue=start_utc,SqlOperator='>=',
                                        LookupName2='CreatedOn',LookupValue2=end+' 18:30:00',SqlOperator2='<',Logic='AND'),
                         Columns=dict(Include_CSV='ProspectID,Source,SourceCampaign,CreatedOn,mx_Student_Source,mx_Student_Stage,mx_Application_Status,mx_Latest_Source,mx_Secondary_Source,mx_Application_Course,mx_Application_Program'),
                         Paging=dict(PageIndex=page,PageSize=100),Sorting=dict(ColumnName='ProspectAutoId',Direction='1'))
            response = session.post(base+'/LeadManagement.svc/Leads.Get',json=query,timeout=(4,20),allow_redirects=False)
            require(response.status_code==200, "LeadSquared read failed")
            body = response.json()
            batch = body.get('Leads') if isinstance(body,dict) else body
            require(isinstance(batch,list), "LeadSquared returned incomplete data")
            for record in batch:
                row = SimpleNamespace(**mirror._parse_lsq_record(record))
                require(row.prospect_id and row.prospect_id not in seen and START<=row.created_on<=end,
                        "LeadSquared coverage could not be verified")
                seen.add(row.prospect_id)
                item = intel.paid(row)
                if item:
                    live[item['id']] = item
            if len(batch)<100:
                if isinstance(body,dict) and 'RecordCount' in body:
                    require(int(body['RecordCount'])==len(seen),'Incomplete LeadSquared page')
                break
        else:
            raise Blocked("LeadSquared paging incomplete")
    db.expire_all()
    rows = db.query(LeadSquaredLead).filter(LeadSquaredLead.account_id==1,LeadSquaredLead.created_on.between(START,end)).all()
    paid = [p for row in rows if (p:=intel.paid(row))]
    marker=db.get(Check,'lsq')
    verify_mirror(paid,live,marker.checked if marker else None,datetime.now(IST))
    return [live[k] for k in sorted(live)]


def build(db, kind, day, dates, asof):
    from backend.db.models import Account
    from backend.services import dsu_data as dsu, dsu_intelligence as intel
    account = db.get(Account,1)
    require(account and account.name.strip().upper()=='DSU' and dsu.DSU_SEASON_START==START, "Check DSU account or season")
    require(kind in ('performance','exceptions') and asof.date()==day and str(day)>START)
    leads = cohort(db,account,day)
    if kind=='exceptions':
        credentials = intel._get_lsq_credentials(account)
        def enrich(item):
            history = intel.history(credentials,item['id'],include_contact=True)
            require(history.get('id')==item['id'])
            return {**item, **history}
        with ThreadPoolExecutor(max_workers=3) as pool:
            enriched=list(pool.map(enrich,leads))
        from backend.services.wa_dsu import Assessment, cipher
        signatures=[case_signature(l) for l in enriched]
        decisions={a.id:json.loads(cipher().decrypt(a.content)) for a in
                   db.query(Assessment).filter(Assessment.id.in_(signatures),
                   Assessment.owner==int(os.environ['WA_DSU_OWNER_ID'])).all()}
        return exceptions(enriched,asof,decisions)
    end = str(day-timedelta(days=1))
    daily = {d: dsu.fetch_dsu_daily_range(str(d),str(d)) for d in dates}
    cumulative = dsu.fetch_dsu_cumulative_range(START,end)
    apps = dsu.fetch_dsu_application_mis(START,end)
    for dt, rows in [*daily.items(),(None,cumulative)]:
        for source in ('Google','Meta'):
            expected = sum(l['source']==source and (dt is None or l['date']==str(dt)) for l in leads)
            require(sum(r[source.lower()+'_leads'] for r in rows)==expected,'Paid-lead counts disagree')
    require(sum(l['submitted'] for l in leads)==apps['grand_total']['submitted'], 'Application counts disagree')
    return performance(daily,cumulative,apps)
