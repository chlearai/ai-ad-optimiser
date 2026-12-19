"""DSU-only conversational actions. No model output can authorise a send."""
import json
import os
import re
from datetime import date, datetime, timedelta
from uuid import uuid4

from sqlalchemy import Column, Integer, LargeBinary, String
from sqlalchemy.exc import IntegrityError
from backend.services import wa_dsu as w


class Message(w.Base):
    __tablename__ = 'wa_dsu_message'
    id = Column(String,primary_key=True)
    at = Column(Integer,index=True,nullable=False)
    channel = Column(String,nullable=False)
    state = Column(String,nullable=False)
    content = Column(LargeBinary,nullable=False)


def material(old,new):
    return (old==0 and new!=0) or (old!=0 and abs(new-old)>=abs(old)*.20)


def reply(text,action='studio',routine=False):
    return dict(text=text,action=action,routine=routine)


def metric_text(m):
    amount = f"₹{round(m['cpl']):,}" if m['leads'] else "undefined (no leads)"
    return f"{m['leads']} leads, ₹{round(m['spend']):,} spend, CPL {amount}"


def period(db,start,end,now,course=''):
    from backend.services import dsu_data
    from backend.services.wa_reports import summary,cohort
    w.require(w.START<=start<=end<str(now.date()),'Use completed DSU season dates only.')
    rows=dsu_data.fetch_dsu_daily_range(start,end)
    leads=cohort(db,db.get(w.Account,1),now.date())
    totals=summary(rows)
    w.require(totals['leads']==sum(start<=l['date']<=end for l in leads),'Source totals differ')
    if course:
        rows=[r for r in rows if r['course'].lower()==course]
        w.require(rows,'No verified rows for that course')
    return summary(rows)


def answer(db,question,now,*,private=True):
    q=' '.join(question.casefold().split()).rstrip('?.!')
    cfg=w.settings(db)
    runs={r.kind:r for r in db.query(w.Run).filter_by(day=str(now.date()))}
    if re.search(r'\b(dsi|mantri|other client|student|mobile|contact|leads? list|phone|email|budget|invoice|payment|complaint|deadline|personal|campaign|password|promise)\b',q):
        return reply('This request needs private owner review. No data or action was shared.','inbox')
    if re.fullmatch(r"(what time are reports scheduled|what[’']?s scheduled|when (will|are|do) (the )?(dsu )?(performance )?reports( scheduled| arrive| go out| sent| due)?|schedule|report time|what[’']?s scheduled for dsu this morning)",q):
        msg='DSU reports are scheduled for 9:00 AM IST, Monday to Saturday, excluding public holidays.'
        if private:
            msg+=' '+('Outgoing messages are paused.' if cfg.paused else
                       'Sending is disabled.' if not w.enabled() else 'Each report is checked independently.')
            msg+=' '+' '.join(w.TITLES[k]+' · '+(runs[k].state if k in runs else 'not prepared')+'.' for k in w.GROUPS)
        return reply(msg,'calendar',True)
    if private and re.search(r'approval|held|hold|recording|evidence|exception|junk|blocked',q):
        pending=[w.TITLES[k]+' · '+(r.reason or ('1 finding for review' if len(r.review)==1 else str(len(r.review))+' findings for review'))
                 for k,r in runs.items() if r.state in ('held','blocked','uncertain','missed')]
        return reply(' '.join(pending) or 'No unresolved report decisions in today’s queue.','review')
    if private and re.search(r'activity|brief|summari[sz]e',q):
        recent=db.query(w.Log).order_by(w.Log.id.desc()).limit(4).all()
        return reply(' · '.join(l.event for l in recent) or 'No DSU activity yet.','activity')
    if private and re.search(r'\b(pause|resume|stop)\b',q):
        return reply('Messages are '+('paused' if cfg.paused else 'not paused')+'. Confirm any change in owner controls.','pause')
    if re.search(r'why|explain|reason|due to|cause|increase|decrease|drop|spike',q):
        return reply('I need supporting evidence before attributing the change. I can compare verified figures without inferring a cause.','perf')
    matches=re.fullmatch(r'(?:compare |show )?(?:dsu )?(?:(b\.tech|bca|mba|bba|b\.com) )?(?:performance|cpl|leads|spend) (\d{4}-\d{2}-\d{2})(?: to (\d{4}-\d{2}-\d{2}))?(?: (?:vs|versus) (\d{4}-\d{2}-\d{2})(?: to (\d{4}-\d{2}-\d{2}))?)?',q)
    if matches:
        course,s,e,s2,e2=matches.groups()
        try:
            first=period(db,s,e or s,now,course)
            result=f"{course or 'DSU'} · {s} to {e or s} · "+metric_text(first)
            if s2:
                w.require(date.fromisoformat(e or s)-date.fromisoformat(s)==date.fromisoformat(e2 or s2)-date.fromisoformat(s2))
                second=period(db,s2,e2 or s2,now,course)
                result+=f". {s2} to {e2 or s2} · "+metric_text(second)
                if private and any(material(second[k] or 0,first[k] or 0) for k in ('leads','cpl')):
                    result+='. Material change. Review evidence before explaining why.'
            return reply(result,'perf',True)
        except Exception:
            return reply('I could not verify both the date coverage and totals. No figures released.','perf')
    if re.fullmatch(r"(?:what (?:was|is) |how many |show )?(?:yesterday[’']?s |dsu |daily )?(?:leads|spend|cpl|cost per lead|performance|applications|cpa)(?: yesterday)?",q):
        run=runs.get('performance')
        if not run or run.state not in ('ready','accepted','delivered') or not run.metrics:
            return reply('The daily totals are not verified yet.','perf')
        m=run.metrics
        if 'application' in q or 'cpa' in q:
            app=m['applications']
            result=str(app['submitted'])+' cumulative applications through '+m['day']
            if app['submitted']:
                result+=f" · ₹{app['cpa']:,} CPA"
        else:
            result=m['day']+' · '+metric_text(m)
        return reply(result,'perf',True)
    if private and re.search('report|performance|application|prepare|delivery|send',q):
        return reply('Open Report studio to prepare and inspect either DSU delivery. Any release uses the current version and its verified group.','studio')
    return reply('I need clarification. Try “What’s scheduled?”, “Yesterday’s CPL” or “Compare leads 2026-12-16 vs 2026-12-15”.','inbox')


def encode(value):
    return w.cipher().encrypt(json.dumps(value).encode())


def decode(row):
    return json.loads(w.cipher().decrypt(row.content))


def classify(question):
    # Optional, explicitly enabled owner prompts only. No CRM rows, group chats or capabilities.
    from backend.services.ai_client import get_gemini_client
    try:
        result=get_gemini_client().models.generate_content(
            model=os.environ['WA_DSU_AI_MODEL'],
            contents='Classify this DSU dashboard question. Return only one word from schedule, approvals, activity, leads, applications, unknown. Question: '+question,
            config={'temperature':0,'max_output_tokens':64})
        return result.text.strip().lower()
    except Exception:
        return 'unknown'


def owner_ask(db,question,now):
    result=answer(db,question,now)
    if (os.getenv('WA_DSU_AI_MODEL') and result['text'].startswith('I need clarification')
            and not re.search(r'[@0-9]|forward|recording|student',question,re.I)):
        intent=classify(question)
        if intent in ('schedule','approvals','activity','leads','applications'):
            result=answer(db,intent,now)
    if w.has_key():
        db.add(Message(id=uuid4().hex,at=int(now.timestamp()),channel='owner',state='private',
                       content=encode(dict(question=question,**result))))
        db.commit()
    return result


def contacts():
    try:
        data=json.loads(os.getenv('WA_DSU_CONTACTS','{}'))
        return {k:[c for c in data[k] if isinstance(c,str) and c] for k in w.GROUPS if isinstance(data.get(k),list)}
    except (ValueError,TypeError,AttributeError):
        return {}


def submit_reply(db,row,now,provider,*,manual=False):
    value=decode(row)
    kind=row.channel
    cfg=w.settings(db)
    w.require(w.enabled() and kind in w.GROUPS and not cfg.paused and value['actor'] in contacts().get(kind,[])
              and value['pinned']==w.fingerprint(w.pins(kind)) and provider.identity(kind),
              'Verify the recipient, sender and owner controls first.')
    db.refresh(cfg)
    w.require(not cfg.paused and (manual or (kind=='performance' and kind not in cfg.takeover and value['routine'])))
    expected='draft' if manual else 'queued'
    changed=db.query(Message).filter_by(id=row.id,state=expected).update({'state':'uncertain'})
    w.require(changed==1,'Reply already handled')
    db.commit()
    try:
        response=provider.call('reply',dict(**w.pins(kind),key=value['key'],text=value['text']))
        if response.get('key')==value['key'] and response.get('status')=='accepted':
            row.state='sent' if manual else 'accepted'
            w.log(db,now,'Owner reply accepted' if manual else 'Automatic reply accepted')
            db.commit()
    except Exception:
        db.rollback()
    return row.state


def inbound(db,event,now,provider):
    # Only authenticated, scoped gateway polling calls this function. Never process the owner's other chats.
    if not w.enabled() or not isinstance(event,dict) or event.get('incoming') is not True:
        return
    kind=next((k for k in w.GROUPS if event.get('group') and event.get('group')==w.pins(k)['group']),None)
    if not kind or event.get('sender')!=w.pins(kind)['sender'] or event.get('actor') not in contacts().get(kind,[]):
        return
    key=event.get('key')
    if (not isinstance(key,str) or not 1<=len(key)<=160 or type(event.get('ts')) is not int or
            not 0<=now.timestamp()-event['ts']<=600 or event.get('type') not in ('text','voice','forward')):
        return
    ident=w.fingerprint([event['sender'],event['group'],key])
    if db.get(Message,ident):
        return
    text=event.get('text')
    if not isinstance(text,str) or not text.strip() or len(text)>2000 or not provider.identity(kind):
        return
    cfg=w.settings(db)
    forward=event.get('type')=='forward' or event.get('forwarded') is True
    result=reply('Forwarded context requires an explicit owner decision.') if forward else answer(db,text,now,private=False)
    state='manual' if kind in cfg.takeover else 'draft'
    if state!='manual' and kind=='performance' and result['routine'] and not cfg.paused and event['ts']>cfg.resumed:
        state='queued'
    value=dict(question=text,key=key,actor=event['actor'],pinned=w.fingerprint(w.pins(kind)),**result)
    row=Message(id=ident,channel=kind,state=state,at=int(now.timestamp()),content=encode(value))
    db.add(row)
    if state=='draft':
        w.log(db,now,'Private reply draft · '+w.TITLES[kind])
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return
    if state=='queued':
        return submit_reply(db,row,now,provider)
    return state


def inbox(db,now):
    data=[]
    if w.has_key():
        for row in db.query(Message).filter(Message.at>=now.timestamp()-90*86400).order_by(Message.at.desc()).limit(80):
            try:
                value=decode(row)
            except Exception:
                continue
            data.append(dict(id=row.id,at=row.at,channel=row.channel,state=row.state,question=value['question'],
                             text=value['text'],edited=bool(value.get('edited')),action=value['action'],revision=w.fingerprint(value)))
    start=int(now.replace(hour=0,minute=0,second=0,microsecond=0).timestamp())
    trend=[0]*14
    for (stamp,) in db.query(Message.at).filter(Message.state=='accepted',Message.at>=start-13*86400):
        offset=(start-stamp+86399)//86400
        if 0<=offset<14:
            trend[13-offset]+=1
    return dict(messages=data,trend=trend)


def poll(db,now):
    db.query(Message).filter(Message.at<now.timestamp()-90*86400).delete(synchronize_session=False)
    db.query(Message).filter(Message.state=='queued',Message.at<now.timestamp()-120).update({'state':'draft'})
    db.commit()
    if not w.enabled() or not contacts():
        return
    provider=w.Gateway()
    for kind,actors in contacts().items():
        if not actors or not provider.identity(kind):
            continue
        events=provider.call('inbox',dict(**w.pins(kind),actors=actors,since=int(now.timestamp())-600))
        for event in events.get('messages',[])[:100]:
            if isinstance(event,dict) and event.get('group')==w.pins(kind)['group']:
                inbound(db,event,now,provider)
