import os,sys,logging,json
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
logging.disable(logging.CRITICAL)
def safe_error(t,v,tb):
    location='unknown'
    while tb:
        if 'dsu_cloud' in tb.tb_frame.f_code.co_filename:
            location=tb.tb_frame.f_code.co_name+'-'+str(tb.tb_lineno)
        tb=tb.tb_next
    print('DSU_STOP',t.__name__,location)
sys.excepthook=safe_error
import psycopg2
from types import SimpleNamespace
url=os.environ.pop('DATABASE_URL','')
if not url:
    sys.exit('No Railway database configured')
with psycopg2.connect(url,sslmode='require',connect_timeout=12) as db:
    db.set_session(readonly=True)
    with db.cursor() as cur:
        cur.execute("select lsq_access_key,lsq_secret_key,lsq_base_url from accounts where id=1 and upper(name)='DSU'")
        key,secret,base=cur.fetchone()
        if not key or not secret:sys.exit('Account does not have direct LSQ configuration')
        creds=(key.strip(),secret.strip(),base.rstrip('/').removesuffix('/v2')+'/v2')
        assert creds[-1]=='https://api-in21.leadsquared.com/v2'
        from datetime import datetime, timezone, timedelta
        from concurrent.futures import ThreadPoolExecutor
        now=datetime.now(timezone(timedelta(hours=5,minutes=30)))
        end=(now.date()-timedelta(days=1)).isoformat()
        cur.execute("""select prospect_id,source,source_campaign,student_source,student_stage,application_status,created_on,course,raw_json
          from leadsquared_leads where account_id=1 and created_on between '2026-12-02' and %s order by synced_at""",(end,))
        rows=[SimpleNamespace(**dict(zip([c.name for c in cur.description],r))) for r in cur.fetchall()]
        cur.execute('select max(synced_at) from leadsquared_leads where account_id=1')
        sync=str(cur.fetchone()[0])
db.close()
from backend.services.dsu_intelligence import paid, evidence, clean, unpack, contact_fields
import re,time
import requests
media={}
remarks={}
def history(creds,pid):
    with requests.Session() as client:
        client.headers.update({'x-LSQ-AccessKey':creds[0],'x-LSQ-SecretKey':creds[1]})
        r=client.get(creds[2]+'/LeadManagement.svc/Leads.GetById',params={'id':pid},timeout=20,allow_redirects=False)
        r.raise_for_status()
        lead=r.json()[0]
        assert lead['ProspectID'].lower()==pid.lower()
        a=dict(profile=True,stage=clean(lead.get('ProspectStage') or lead.get('Stage')),callStatus=clean(lead.get('mx_Call_Status')),complete=False,events=[])
        a['contact']=dict(**contact_fields(lead),owner=clean(lead.get('OwnerIdName') or lead.get('OwnerName')))
        if lead.get('mx_Application_Status'):
            from backend.services.dsu_data import APPLICATION_SUBMITTED_STATUSES
            a['submitted']=lead['mx_Application_Status'].strip().lower() in APPLICATION_SUBMITTED_STATUSES
        offset=0
        seen=set()
        while offset<5000:
            r=client.post(creds[2]+'/ProspectActivity.svc/Retrieve',params={'leadId':pid},json={'Paging':{'Offset':str(offset),'RowCount':'50'}},timeout=20,allow_redirects=False)
            r.raise_for_status()
            payload=r.json()
            batch=payload['ProspectActivities'] or []
            for item in batch:
                assert (item.get('RelatedProspectId') or pid).lower()==pid.lower()
                ev=evidence(item)
                if not ev or (ev.get('at') and ev['at']>now.isoformat()):continue
                if ev['kind'] in ('Inbound','Outbound'):
                    f=unpack(item)
                    links=[]
                    for k in ('ResourceUrl','mx_Custom_4','ActivityEvent_Note','RecordingURL','RecordingUrl'):
                        for u in re.findall(r"""https?://[^\s<>"']+?\.(?:mp3|wav|ogg|m4a)(?:\?[^\s<>"']+)?""",str(f.get(k) or ''),re.I):
                            if u not in links:links.append(u)
                    media[(pid[:8],ev['at'],ev['kind'])]=links
                    ev['recording']=any(re.search(r'https?://[^\s"<>]+\.(?:mp3|wav|ogg|m4a)\b',str(f.get(k) or ''),re.I)
                                        for k in ('ActivityEvent_Note','ResourceUrl','mx_Custom_4','RecordingURL','RecordingUrl'))
                uid=(item.get('Id'),ev['kind'],ev['at'],ev['status'],ev['outcome'])
                if uid not in seen:a['events'].append(ev)
                seen.add(uid)
            offset+=len(batch)
            if offset>=int(payload['RecordCount']):
                a['complete']=True
                break
            if not batch:break
        a['events'].sort(key=lambda e:e['at'] or '',reverse=True)
        return a
cohort={r.prospect_id:paid(r) for r in rows}
def read(v):
    pid=v.pop('id')
    for retry in range(3):
        try:
            a=history(creds,pid)
        except (requests.RequestException, ValueError, IndexError, KeyError):
            if retry==2:raise
            time.sleep(2**retry)
            continue
        if a['complete'] and a['profile']:break
    assert a['complete'] and a['profile']
    v.update(ref=pid[:8],stage=a.get('stage') or v['stage'],callStatus=a.get('callStatus'),submitted=a.get('submitted',v['submitted']),complete=a['complete'],profile=a['profile'])
    v.pop('campaign')
    remarks[pid[:8]]=[(e['at'],e['kind'],e['note']) for e in a['events'] if e['note'] and e['kind'] in ('Note','Feedback')]
    for e in a['events']:
        e.pop('author',None)
        if e['kind']!='Feedback': e['note']='available' if e['note'] else ''
    v['events']=a['events']
    return v,a.pop('contact')
with ThreadPoolExecutor(max_workers=3) as pool:
    leads,contacts=map(list,zip(*pool.map(read, filter(None,cohort.values()))))
assert leads and not sys.flags.optimize
print('As of',now,'sync UTC',sync,'total',len(leads),'complete',sum(l['complete'] and l['profile'] for l in leads))
out=Path(os.environ['DSU_WORK']) / ('dsu-audit-'+end+'.json')
out.write_text(json.dumps(dict(asOf=now.isoformat(),end=end,sync=sync,leads=leads)),encoding='utf8')
from dsu_escalation import generate
try:
    generate(now,end,sync,leads,contacts)
except RuntimeError as exc:
    if str(exc)!='Review required before publishing' or not os.getenv('DSU_AUDIT_MODEL'):
        raise
    from audio_review import review
    review(now,leads,contacts,media,remarks)
    generate(now,end,sync,leads,contacts)
