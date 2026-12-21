import json, subprocess, math, os, tempfile
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from openpyxl import Workbook,load_workbook
from openpyxl.styles import Alignment,Font,PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from PIL import Image,ImageDraw,ImageFont

BASE=Path(os.environ['DSU_WORK'])
IST=timezone(timedelta(hours=5,minutes=30))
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
        assert len(values)==len(widths)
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
    assert ws.max_row==len(rows)+1 and ws.max_column==len(headers)
    assert not any(c.data_type=='f' for line in ws for c in line)
    for i,row in enumerate(rows,2):
        assert [c.value for c in ws[i][:4]]==[v or 'Not recorded' for v in row[:4]]
    check.close()

def generate(now,end,sync,leads,contacts):
    synced=datetime.fromisoformat(sync).replace(tzinfo=timezone.utc)
    assert synced.astimezone(IST).date()==now.date() and abs((now-synced).total_seconds())<7200,'Stale LSQ mirror'
    assert all('2026-12-02'<=r['date']<=end for r in leads)
    payload=json.dumps(dict(asOf=now.isoformat(),leads=leads)).encode()
    result=json.loads(subprocess.run(['node',str(Path(__file__).with_name('dsu_exceptions.cjs'))],input=payload,stdout=subprocess.PIPE,check=True).stdout)
    late,review=result['late'],result['review']
    date=now.strftime('%d-%b-%Y')
    folder=BASE/'DSU-Escalations'/now.date().isoformat()
    folder.mkdir(parents=True,exist_ok=True)
    ready=folder/'verified-delivery.json'
    ready.unlink(missing_ok=True)
    names=['DSU_Daily_Escalation_','DSU_Unattempted_Above_24Hrs_','DSU_Disposition_Review_']
    files=[name+date+('.xlsx' if i else '.png') for i,name in enumerate(names)]
    base='Sl No.|Student name|Mobile number|Email ID|Course|Lead source'
    widths=[10,27,20,36,21,18]
    def identity(i,x):
        k=x['index']
        r=leads[k]
        c=contacts[k]
        return [i,c['name'],c['mobile'],c['email'],r['program'],r['source']],r,c['owner']
    bands=[band(x['age']) for x in late]
    from dsu_verdicts import assess
    assert len({r['ref'] for r in leads})==len(leads)==len(contacts)
    assert all(r['profile'] and r['complete'] and r['stage'] for r in leads)
    verified,junk=assess(leads,review,folder)
    assert {x['index'] for x in late}=={i for i,r in enumerate(leads) if (now-datetime.fromisoformat(r['created'])).total_seconds()>86400 and not any(e['kind']=='Outbound' for e in r['events'])}
    chosen=sorted([x for x in review if verified[x['index']][0] in ('Confirmed','Clarification')],key=lambda x:verified[x['index']][0]!='Confirmed')
    totals=Counter(verified[x['index']][0] for x in chosen)
    counts=Counter(verified[i][4] for i in junk)
    assert totals.total()==len(chosen) and counts.total()==len(junk)
    assert len(set(x['index'] for x in chosen))==len(chosen)
    assert all(contacts[i]['name'] and (contacts[i]['mobile'] or contacts[i]['email']) for i in set(verified)|{x['index'] for x in late})
    overlap=len(junk & {x['index'] for x in chosen})
    weekend=None
    if now.weekday()==0:
        saturday=(now.date()-timedelta(days=2)).isoformat()
        cohort={i for i,r in enumerate(leads) if saturday<=r['date']<=end}
        weekend_calls=[(i,e) for i,r in enumerate(leads) for e in r['events']
               if e['kind']=='Outbound' and e['at'] and saturday<=e['at'][:10]<=end]
        weekend=(saturday,len(cohort),sum(leads[i]['source']=='Google' for i in cohort),
                 sum(leads[i]['source']=='Meta' for i in cohort),len(weekend_calls),
                 len({i for i,e in weekend_calls}),len({i for i,e in weekend_calls} & cohort))
    files.append('DSU_Junk_Analysis_'+date+'.xlsx')
    def eventtime(e):
        return datetime.fromisoformat(e['at']).astimezone(IST).replace(tzinfo=None) if e and e['at'] else None
    def verify_sheet(file,expected):
        sheet=load_workbook(file).active
        assert len(expected)+1==sheet.max_row
        for row,source in zip(list(sheet.values)[1:],expected):
            for actual,want in zip(row,source):
                if want is None or want=='':want='Not recorded'
                if isinstance(want,datetime):assert abs((actual-want).total_seconds())<1
                else:assert actual==want
        sheet.parent.close()
    def weekend_columns(file,indices):
        if not weekend:return
        book=load_workbook(file)
        sheet=book.active
        assert sheet.max_row==len(indices)+1
        width=sheet.max_column
        from copy import copy
        for offset,title in enumerate(['Sat–Sun enquiry','Sat–Sun outbound calls'],1):
            sheet.column_dimensions[get_column_letter(width+offset)].width=27
            for n,index in enumerate([None]+indices,1):
                value=title if index is None else (('Yes' if index in cohort else 'No') if offset==1 else sum(i==index for i,e in weekend_calls))
                c=sheet.cell(n,width+offset,value)
                c._style=copy(sheet.cell(n,1)._style)
        sheet.auto_filter.ref=sheet.dimensions
        book.save(file)
        book.close()
        verify=load_workbook(file,read_only=True)
        assert verify.active.max_column==width+2 and verify.active.max_row==len(indices)+1
        verify.close()
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        paths=[Path(tmp)/name for name in files]
        data=[]
        for i,x in enumerate(late,1):
            who,r,owner=identity(i,x)
            created=datetime.fromisoformat(r['created']).astimezone(IST).replace(tzinfo=None)
            data.append(who+[created,owner,timedelta(seconds=int(x['age']/1000)),r['stage'],AGE[bands[i-1]]+' • No outbound attempt logged in LSQ.'])
        excel(paths[1],'Over 24 hours',(base+'|Lead created · IST|Lead owner|Hours elapsed|Current stage|Audit observation').split('|'),widths+[24,26,19,24,43],data,bands)
        verify_sheet(paths[1],data)
        data=[]
        for i,x in enumerate(chosen,1):
            who,r,owner=identity(i,x)
            v=verified[x['index']]
            data.append([i,v[0]]+who[1:]+[owner,r['stage'],v[2],v[1],v[3],x['attempts'],x['connected'],timedelta(seconds=x['talk']) if x['talk'] is not None else None,x['status'],x['disposition'],x['reason']])
        excel(paths[2],'Disposition review',('Sl No.|Finding|Student name|Mobile number|Email ID|Course|Lead source|Lead owner|LSQ stage|Recording audit|Evidence · IST and audio offset|Audio coverage|Outbound attempts|Connected logs|Logged talk time|Call logs · IST|LSQ feedback · IST|Reason').split('|'),[10,21]+widths[1:]+[25,23,63,34,38,21,18,21,44,46,34],data)
        verify_sheet(paths[2],data)
        data=[]
        for i,k in enumerate(sorted(junk,key=lambda k:verified[k][4],reverse=True),1):
            who,r,owner=identity(i,{'index':k})
            v=verified[k]
            close=next((e for e in r['events'] if e['kind']=='Stage' and e['outcome'].lower()=='junk'),None)
            before=[e for e in r['events'] if not close or e['at']<=close['at']]
            reason=next((e['reason'] for e in before if e['kind']=='Feedback' and e['reason']),'Not recorded')
            calls=[e for e in before if e['kind'] in ('Inbound','Outbound')]
            answers=[e for e in calls if e['status'].lower() in ('answered','connected','successfully connected')]
            prior=any(e['kind']=='Feedback' and e['outcome'].lower()=='interested' for e in before)
            data.append([i,v[4]]+who[1:]+[owner,reason,v[5],eventtime(close),v[1],v[3],v[2],sum(e['kind']=='Outbound' for e in calls),len(answers),timedelta(seconds=sum(e['seconds'] for e in answers)) if all(e['seconds'] is not None for e in answers) else None,'Yes' if prior else 'No',v[0] if v[0] in totals else 'No'])
        excel(paths[3],'Junk analysis','Sl No.|Reason evidence|Student name|Mobile number|Email ID|Course|Lead source|Lead owner|LSQ reason|Evidence for reason|Marked Junk · IST|Call reviewed · IST|Audio coverage|What the recording shows|Attempts by closure|Answered by closure|Logged talk by closure|Prior interest logged|Disposition review'.split('|'),[10,23]+widths[1:]+[25,36,55,24,34,38,58,21,22,25,22,24],data)
        verify_sheet(paths[3],data)
        weekend_columns(paths[1],[x['index'] for x in late])
        weekend_columns(paths[2],[x['index'] for x in chosen])
        weekend_columns(paths[3],sorted(junk,key=lambda k:verified[k][4],reverse=True))
        from dsu_verdicts import signature
        reviewed = {signature(leads[i]) for i in junk} == {
            '831d8dd5767640cedabe837b8bc8ad8ae5f3377a3ae392f0a3be92d72d563626',
            '3341850b90b71d93a20ad5342985a49e93a7333af4de70eb420a70600d22a551',
            'e360325e01bde04ada45c7fdb34cd16a516e7cea12014781f9b21c5f1109bb32',
            'b588f6ff2516720895dcfd1eec6df672b26907ecf77981cddf54ad56ea49cd26',
            'f71544cece3651bba30ddb7c0bfefc87bbaf39bf9f77668e50a5420d93641f25'}
        draw_verified(paths[0],now,end,len(leads),bands,totals,counts,overlap,reviewed,weekend)
        for p in paths:os.replace(p,folder/p.name)
    import hashlib
    bundle=dict(asOf=now.isoformat(),end=end,weekend=weekend,total=len(leads),
                rows=[len(late),len(chosen),len(junk)],
                files=[dict(path=(folder/f).resolve().as_posix(),
                            sha256=hashlib.sha256((folder/f).read_bytes()).hexdigest()) for f in files])
    temp=ready.with_suffix('.tmp')
    temp.write_text(json.dumps(bundle),encoding='utf8')
    os.replace(temp,ready)
    print('Verified daily files',folder,files,'Over 24h',len(late),'Review',dict(totals),'Junk',dict(counts),'Overlap',overlap)

def draw_verified(path,now,end,total,bands,totals,counts,overlap,reviewed=False,weekend=None):
    extra=116 if reviewed else 0
    w,h=1080,1530+extra+(210 if weekend else 0)
    image=Image.new('RGB',(w,h),'#EFF4F8')
    d=ImageDraw.Draw(image)
    def text(x,y,t,size=31,color='#16334B',bold=False,right=False,limit=970):
        while True:
            font=ImageFont.truetype('/usr/share/fonts/truetype/liberation2/LiberationSans-'+('Bold' if bold else 'Regular')+'.ttf' if os.name!='nt' else 'C:/Windows/Fonts/segoeui'+('b' if bold else '')+'.ttf',size)
            if d.textlength(str(t),font=font)<=limit:break
            size-=1
        assert size>=20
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
        text(1000,y+161,f'{count/total:.1%} of paid leads',33,color,True,True)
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
    if reviewed:
        text(80,1405,'Of the 5 leads marked as Junk by DSU, none could be confirmed',29,'#146B70',True,limit=925)
        text(80,1450,'as irrelevant based on the call recordings and LSQ activity history.',29,'#146B70',True,limit=925)
    text(55,1428+extra,f'Leads in both the disposition and Junk lists: {overlap}. Counts overlap.',26,'#405971')
    text(55,1480+extra,'Source · LSQ activity and available audio. Unverified reasons may have other evidence.',24,'#405971')
    if weekend:
        start,new,google,meta,calls,reached,attempted=weekend
        y=h-210
        d.rounded_rectangle((40,y,1040,h-20),radius=25,fill='#112F49')
        text(75,y+37,'Saturday + Sunday   /   '+datetime.fromisoformat(start).strftime('%d %b')+' – '+datetime.fromisoformat(end).strftime('%d %b %Y'),32,'#81E3D7',True)
        text(75,y+85,f'{new} new paid leads   ·   Google {google}   ·   Meta {meta}',30,'white',True)
        text(75,y+126,f'{attempted} of {new} new leads had a weekend outbound attempt.',26,'white')
        text(75,y+162,f'All paid leads combined · {calls} weekend calls to {reached} distinct leads',25,'#D3E2EF')
    image.save(path)
    Image.open(path).verify()
