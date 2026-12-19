"""Private DSU workspace. The older manifest key has no access to these routes."""
import os
import json
from typing import Literal
from datetime import date, datetime, timedelta
from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm.exc import StaleDataError

from backend.db.database import get_db
from backend.db.models import Account
from backend.routes.auth import get_current_user_required
from backend.services import wa_dsu as w
from backend.services import wa_assistant as assistant

router = APIRouter(prefix='/api/wa-scheduler/dsu',tags=['WA Scheduler'])


def require_owner(user=Depends(get_current_user_required)):
    if not w.owner_ok(user):
        raise HTTPException(403,'This workspace requires the configured DSU owner account.')
    return user


def access(response:Response, db=Depends(get_db), user=Depends(require_owner)):
    response.headers['Cache-Control']='private, no-store'
    account=db.get(Account,1)
    if not account or not account.is_active or account.name.strip().upper()!='DSU':
        raise HTTPException(404,'DSU account is unavailable.')
    return user


def snapshot(db,user,now):
    cfg=w.settings(db)
    today=now.date()
    runs=db.query(w.Run).filter(w.Run.day==str(today)).all()
    history=db.query(w.Log).order_by(w.Log.id.desc()).limit(60).all()
    calendar=[]
    for i in range(14):
        day=today+timedelta(days=i)
        calendar.append(dict(date=str(day),active=w.workday(cfg,day),reason='Sunday' if day.weekday()==6 else
                             'Public holiday or closure' if str(day) in cfg.holidays else
                             'Working day' if w.workday(cfg,day) else 'Calendar not reviewed'))
    return dict(**assistant.inbox(db,now),owner=user.full_name or user.email,client='DSU',now=now.isoformat(),
        model=bool(os.getenv('WA_DSU_AI_MODEL')),health={k:w.connected(db,k,now) for k in w.GROUPS},
        paused=cfg.paused,configured=w.configured(),enabled=w.enabled(),storage=w.has_key(),
        calendar=calendar,settings=dict(start=cfg.start,through=cfg.through,source=cfg.source,
        holidays=cfg.holidays,reviewed=cfg.reviewed,revision=cfg.revision,takeover=cfg.takeover),
        runs=[dict(id=r.id,kind=r.kind,day=r.day,state=r.state,checked=r.checked,version=r.version,
                   files=[f['name'] for f in r.files] if r.payload else [],count=len(r.files),
                   recoverable=w.recoverable(r),receipts=r.receipts,sent=r.sent,reason=r.reason,review=r.review,metrics=r.metrics) for r in runs],
        history=[dict(at=l.at,event=l.event,subject=l.subject) for l in history])


@router.get('')
def overview(user=Depends(access),db=Depends(get_db)):
    return snapshot(db,user,datetime.now(w.IST))


class Command(BaseModel):
    model_config=ConfigDict(extra='forbid')
    text:str=Field(min_length=1,max_length=2000)


@router.post('/ask')
def ask(body:Command,user=Depends(access),db=Depends(get_db)):
    if not body.text.strip():
        raise HTTPException(422,'Enter a question')
    return assistant.owner_ask(db,body.text.strip(),datetime.now(w.IST))


class Reply(BaseModel):
    model_config=ConfigDict(extra='forbid')
    action:str
    revision:str
    text:str=Field(default='',max_length=1500)


@router.post('/messages/{ident}')
def respond(ident:str,body:Reply,user=Depends(access),db=Depends(get_db)):
    now=datetime.now(w.IST)
    row=db.query(assistant.Message).filter_by(id=ident).with_for_update().first()
    if not row:
        raise HTTPException(404,'Conversation unavailable')
    try:
        value=assistant.decode(row)
        w.require(body.revision==w.fingerprint(value),'Draft changed. Refresh first.')
        if body.action=='delete':
            w.require(row.channel=='owner','Only private conversation history can be deleted here')
            db.delete(row)
        else:
            w.require(row.state in ('draft','manual') and row.channel in w.GROUPS,'Reply already handled')
            if body.action=='dismiss':
                row.state='dismissed'
            elif body.action=='edit':
                w.require(body.text.strip(),'Enter your reply')
                row.content=assistant.encode(dict(value,text=body.text.strip(),edited=True))
                row.state='draft'
            elif body.action=='send':
                w.require(row.state=='draft' and value.get('edited') and now.timestamp()-row.at<86400,
                          'Save a reviewed reply to a recent message first.')
                assistant.submit_reply(db,row,now,w.Gateway(),manual=True)
            else:
                raise w.Blocked('Unknown action')
        db.commit()
        return snapshot(db,user,now)
    except w.Blocked as exc:
        db.rollback()
        raise HTTPException(409,str(exc)) from None


class Action(BaseModel):
    model_config=ConfigDict(extra='forbid')
    action:str
    kind:str=''
    version:str=''
    revision:int=0
    start:date|None=None
    through:date|None=None
    source:str=Field(default='',max_length=120)
    holidays:list[date]=Field(default_factory=list,max_length=380)


class Evidence(BaseModel):
    model_config=ConfigDict(extra='forbid')
    signature:str
    version:str
    reference:str=Field(pattern=r'^(?:[01]\d|2[0-3]):[0-5]\d IST \d{2,3}:[0-5]\d$')
    outcome:Literal['Confirmed','Clarification','Exclude']
    relevance:Literal['Unknown','Irrelevant','Not confirmed']='Unknown'
    support:Literal['Supported','Partial','Unverified']


@router.post('/assessment')
def assess(body:Evidence,user=Depends(access),db=Depends(get_db)):
    now=datetime.now(w.IST)
    run=db.query(w.Run).filter_by(day=str(now.date()),kind='exceptions').with_for_update().first()
    if not run or run.state not in ('held','missed') or run.version!=body.version or not any(
            r.get('signature')==body.signature for r in run.review):
        raise HTTPException(409,'The evidence changed. Check the latest report.')
    data=dict(outcome=body.outcome,support=body.support,reference=body.reference,relevance=body.relevance)
    db.merge(w.Assessment(id=body.signature,owner=user.id,at=int(now.timestamp()),
                          content=w.cipher().encrypt(json.dumps(data).encode())))
    w.log(db,now,'Owner recorded call evidence',run)
    run.state,run.reason='pending','Refresh from InsightDesk to apply the recording review.'
    run.version,run.evidence,run.approved,run.payload='','','',None
    run.review,run.files,run.metrics,run.window,run.retry=[],[],{},0,False
    db.commit()
    return snapshot(db,user,now)


@router.post('/control')
def control(body:Action,user=Depends(access),db=Depends(get_db)):
    now=datetime.now(w.IST)
    cfg=w.settings(db)
    action=body.action
    try:
        if action in ('pause','resume','calendar','takeover','restore'):
            w.require(cfg.revision==body.revision,'Controls changed. Refresh and try again.')
            if action=='calendar':
                w.require(body.start and body.through and body.source.strip() and
                          w.START<str(body.start)<=str(now.date())<=str(body.through) and
                          (body.through-body.start).days<=730 and all(body.start<=d<=body.through for d in body.holidays),
                          'Check dates, calendar source and holiday range.')
                existing=db.query(w.Run).filter_by(day=str(now.date())).all()
                w.require(not any(r.state=='sending' for r in existing),'Wait until submission finishes.')
                cfg.start,cfg.through,cfg.holidays=str(body.start),str(body.through),sorted(set(map(str,body.holidays)))
                cfg.source,cfg.reviewed=body.source.strip(),int(now.timestamp())
                for r in existing:
                    if r.state not in w.TERMINAL:
                        r.state,r.reason,r.phase='pending','Calendar changed. Regenerate.',0
                        r.approved,r.version,r.evidence,r.payload,r.files,r.review,r.metrics='','','',None,[],[],{}
            elif action in ('takeover','restore'):
                w.require(body.kind in w.GROUPS)
                chosen=set(cfg.takeover)
                (chosen.add if action=='takeover' else chosen.discard)(body.kind)
                cfg.takeover=sorted(chosen)
            else:
                cfg.paused=action=='pause'
                if not cfg.paused:
                    cfg.resumed=int(now.timestamp())
                if now.hour>=9:
                    for r in db.query(w.Run).filter_by(day=str(now.date()),state='ready'):
                        r.state='uncertain' if r.recovery else 'missed'
            w.log(db,now,'Owner · '+action)
            db.commit()
        else:
            w.require(body.kind in w.GROUPS)
            if action=='prepare':
                w.require(w.has_key(),'Configure encrypted report storage first.')
                w.prepare(db,body.kind,now)
            else:
                run=db.get(w.Run,str(now.date())+'-'+body.kind)
                w.decision(db,run,action,body.version,now)
        return snapshot(db,user,now)
    except (w.Blocked,StaleDataError) as exc:
        db.rollback()
        raise HTTPException(409,str(exc) if isinstance(exc,w.Blocked) else 'Workspace changed. Please refresh.') from None


@router.get('/files/{run_id}/{index}')
def attachment(run_id:str,index:int,version:str,user=Depends(access),db=Depends(get_db)):
    run=db.get(w.Run,run_id)
    if not (run and run.day==str(datetime.now(w.IST).date()) and run.version==version and
            run.payload and 0<=index<len(run.files)):
        raise HTTPException(404,'Report version unavailable')
    try:
        data=w.protected_files(run)[index]
    except w.Blocked as exc:
        raise HTTPException(409,str(exc)) from None
    name=run.files[index]['name']
    return Response(data,media_type='image/png' if name.endswith('.png') else
        'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        headers={'Cache-Control':'private, no-store','Content-Disposition':'attachment; filename="'+name+'"',
                 'X-Content-Type-Options':'nosniff'})
