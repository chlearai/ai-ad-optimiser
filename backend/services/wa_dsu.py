"""DSU only. The hosted worker is independent of the legacy Windows manifest queue."""
import base64
import json
import logging
import os
import time
from datetime import date, datetime, timedelta
from urllib.parse import urlsplit

import requests
from cryptography.fernet import Fernet
from sqlalchemy import Boolean, Column, Integer, JSON, LargeBinary, String
from sqlalchemy.exc import IntegrityError

from backend.db.database import Base, SessionLocal
from backend.db.models import Account, User
from backend.services.wa_reports import IST, START, Blocked, Bundle, build, fingerprint, require

GROUPS = {'performance':'CHLEAR-DSU-Reports','exceptions':'DSU | CHLEAR - Official Group'}
TITLES = {'performance':'Performance Reports','exceptions':'Lead Exceptions'}
TERMINAL = {'accepted','delivered','skipped','sending','uncertain','expired','rejected'}
RULES = 'dsu-v1'
logger = logging.getLogger('AdOptima')


class Settings(Base):
    __tablename__ = 'wa_dsu_settings'
    id = Column(Integer, primary_key=True)
    paused = Column(Boolean, default=False)
    start = Column(String, default='')
    through = Column(String, default='')
    holidays = Column(JSON, default=list)
    source = Column(String, default='')
    reviewed = Column(Integer, default=0)
    revision = Column(Integer, default=1)
    takeover = Column(JSON, default=list)
    resumed = Column(Integer, default=0)
    __mapper_args__ = {'version_id_col':revision}


class Run(Base):
    __tablename__ = 'wa_dsu_run'
    id = Column(String, primary_key=True)
    kind = Column(String, nullable=False)
    day = Column(String, index=True, nullable=False)
    phase = Column(Integer, default=0)
    state = Column(String, default='pending')
    reason = Column(String, default='')
    checked = Column(Integer, default=0)
    sent = Column(Integer, default=0)
    window = Column(Integer, default=0)
    manual_hold = Column(Boolean, default=False)
    retry = Column(Boolean, default=False)
    receipts = Column(JSON, default=dict)
    reconciled = Column(Integer, default=0)
    recovery = Column(Boolean, default=False)
    version = Column(String, default='')
    approved = Column(String, default='')
    evidence = Column(String, default='')
    pinned = Column(String, default='')
    files = Column(JSON, default=list)
    review = Column(JSON, default=list)
    metrics = Column(JSON, default=dict)
    payload = Column(LargeBinary)
    revision = Column(Integer, default=1)
    __mapper_args__ = {'version_id_col':revision}


class Assessment(Base):
    __tablename__ = 'wa_dsu_assessment'
    id = Column(String,primary_key=True)
    at = Column(Integer,nullable=False)
    owner = Column(Integer,nullable=False)
    content = Column(LargeBinary,nullable=False)


class Check(Base):
    __tablename__ = 'wa_dsu_check'
    name = Column(String, primary_key=True)
    checked = Column(Integer, nullable=False)
    binding = Column(String, nullable=False)


class Log(Base):
    __tablename__ = 'wa_dsu_log'
    id = Column(Integer, primary_key=True)
    at = Column(Integer, nullable=False, index=True)
    subject = Column(String, nullable=False)
    event = Column(String, nullable=False)
    version = Column(String, default='')


def alert_owner(db,now,provider):
    """Optional private nudge. No contact data or report files in alerts."""
    owner=os.getenv('WA_DSU_ALERT_OWNER')
    if not owner or not enabled() or settings(db).paused or (now.hour,now.minute)<(8,30):
        return
    for run in db.query(Run).filter(Run.day==str(now.date()), Run.state.in_(['held','blocked','missed','uncertain'])).all():
        key=fingerprint([owner,run.id,run.state,run.version,run.reason])
        if db.query(Log).filter_by(event='Owner alert requested',version=key).first():
            continue
        target=dict(owner=owner,sender=pins(run.kind)['sender'])
        verified=provider.call('verify-owner',target)
        if verified.get('verified') is not True or not all(verified.get(k)==v for k,v in target.items()):
            continue
        db.add(Log(at=int(now.timestamp()),subject=run.id,event='Owner alert requested',version=key))
        db.commit()
        if not settings(db).paused:
            provider.call('owner-alert',dict(**target,key=key,text='DSU · '+TITLES[run.kind]+' needs your attention in WA Scheduler.'))


def log(db, now, event, run=None):
    db.add(Log(at=int(now.timestamp()),subject=run.id if run else 'DSU',event=event,
               version=run.version if run else RULES))


def owner_ok(user):
    return bool(user and user.is_active and user.role in ('admin','superadmin')
                and str(user.id)==os.getenv('WA_DSU_OWNER_ID'))


def settings(db):
    cfg = db.get(Settings,1)
    if not cfg:
        cfg = Settings(id=1)
        db.add(cfg)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            cfg = db.get(Settings,1)
    return cfg


def cipher():
    try:
        return Fernet(os.environ['WA_DSU_KEY'].encode())
    except (KeyError, ValueError, TypeError):
        raise Blocked('Configure the DSU file encryption key') from None


def has_key():
    try:
        cipher()
        return True
    except Blocked:
        return False


def workday(cfg, day):
    return bool(cfg.start and cfg.start<=str(day)<=cfg.through and day.weekday()!=6 and str(day) not in cfg.holidays)


def coverage(cfg, day):
    require(workday(cfg,day), "Date outside the reviewed working calendar")
    result = []
    while day>date.fromisoformat(START):
        day -= timedelta(days=1)
        result.append(day)
        if workday(cfg,day) or str(day)<cfg.start:
            break
    return result[::-1]


def pins(kind):
    return dict(sender=os.getenv('WA_DSU_SENDER_ID',''), group=os.getenv('WA_DSU_'+kind.upper()+'_ID',''),
                audience=os.getenv('WA_DSU_'+kind.upper()+'_AUDIENCE',''),name=GROUPS[kind])


def configured():
    url = urlsplit(os.getenv('WA_DSU_GATEWAY',''))
    return bool(url.scheme=='https' and url.hostname and not url.username and not url.password and
                not url.query and not url.fragment and os.getenv('WA_DSU_GATEWAY_TOKEN') and
                all(all(pins(k).values()) for k in GROUPS) and
                pins('performance')['group']!=pins('exceptions')['group'])


def enabled():
    return configured() and has_key() and os.getenv('WA_DSU_LIVE')=='approved' and os.getenv('WA_DSU_PRIVACY')=='approved'


class Gateway:
    """Contract for an approved group-capable sender. No credentials in the browser."""
    def call(self, path, data):
        require(configured(), "WhatsApp sender not configured")
        resp = requests.post(os.environ['WA_DSU_GATEWAY'].rstrip('/')+'/'+path,
                             json=data,headers={'Authorization':'Bearer '+os.environ['WA_DSU_GATEWAY_TOKEN']},
                             timeout=(4,15),allow_redirects=False)
        require(resp.status_code==200, "Sender unavailable")
        return resp.json()

    def identity(self, kind):
        bound = pins(kind)
        result = self.call('verify',bound)
        return result.get('verified') is True and all(result.get(k)==v for k,v in bound.items())

    def send(self, kind, key, name, blob):
        result = self.call('submit',dict(**pins(kind),key=key,nameOfFile=name,
                                        content=base64.b64encode(blob).decode()))
        return result.get('status') if result.get('key')==key else 'uncertain'


def healthy(kind,provider):
    try:
        return bool(enabled() and provider.identity(kind))
    except Exception:
        return False


def connected(db,kind,now):
    if not enabled():
        return False
    check = db.get(Check,kind)
    return bool(check and 0<=now.timestamp()-check.checked<120
                and check.binding==fingerprint(pins(kind)))


def probe(db,now):
    if enabled():
        gateway=Gateway()
        for kind in GROUPS:
            binding=fingerprint(pins(kind)) if healthy(kind,gateway) else ''
            db.merge(Check(name=kind,checked=int(now.timestamp()),binding=binding))
            db.commit()


def protected_files(run):
    try:
        raw = json.loads(cipher().decrypt(run.payload))
        require(raw['version']==run.version and len(raw['items'])==len(run.files))
        result = [base64.b64decode(s,validate=True) for s in raw['items']]
        require(all(blob and fingerprint(blob.hex())==f['digest'] for blob,f in zip(result,run.files)))
        return result
    except Exception:
        raise Blocked('Attachments cannot be verified. Regenerate the report.') from None


def init_run(db,kind,day):
    require(kind in GROUPS)
    ident = str(day)+'-'+kind
    run = db.get(Run,ident)
    if not run:
        run = Run(id=ident,kind=kind,day=str(day))
        db.add(run)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            run = db.get(Run,ident)
    return run


def prepare(db,kind,now,phase=0):
    cfg = settings(db)
    dates = coverage(cfg,now.date())
    run = init_run(db,kind,now.date())
    if run.state in TERMINAL or run.sent:
        return
    revision, calendar = run.revision, cfg.revision
    db.commit()
    try:
        box = cipher()
        bundle = build(db,kind,now.date(),dates,now)
        require(bundle.files and all(data for _,data in bundle.files), "Empty attachment")
        bound = fingerprint([RULES,run.id,pins(kind),[str(d) for d in dates],os.getenv('WA_DSU_OWNER_ID')])
        evidence = fingerprint([bound,bundle.evidence,bundle.review])
        error = ''
    except Blocked as exc:
        error = str(exc)
    except Exception:
        error = 'Source or attachment unavailable. Check InsightDesk and retry.'
    db.rollback()
    db.refresh(run)
    if run.revision!=revision or settings(db).revision!=calendar:
        return
    previous = run.state
    late = now.hour>=9
    run.window,run.retry=0,False
    run.phase = max(run.phase,phase)
    run.checked = int(now.timestamp())
    if error:
        run.state,run.reason,run.payload = 'blocked',error,None
        run.files,run.review,run.metrics = [],[],{}
        run.version = run.approved = run.evidence = ''
    else:
        if evidence!=run.evidence or not run.payload:
            run.files = [dict(name=n,size=len(b),digest=fingerprint(b.hex())) for n,b in bundle.files]
            run.version = fingerprint([evidence,run.files])
            run.evidence, run.pinned, run.approved = evidence, bound, ''
            run.review,run.metrics = bundle.review,bundle.metrics
            run.payload = box.encrypt(json.dumps(dict(version=run.version,
                items=[base64.b64encode(b).decode() for _,b in bundle.files])).encode())
        run.reason = ''
        run.state = 'held' if run.manual_hold or (run.review and run.approved!=run.version) else 'missed' if late else 'ready'
    if previous!=run.state or phase==510:
        log(db,now,TITLES[kind]+' · '+run.state,run)
    db.commit()


def recoverable(run):
    if not run or run.state!='uncertain' or not run.reconciled or not run.payload or run.sent>=len(run.files):
        return False
    for index in range(len(run.files)):
        status=run.receipts.get(run.id+'-'+str(index))
        if index<run.sent and status not in ('accepted','delivered'):
            return False
        if index>=run.sent and status not in (None,'rejected'):
            return False
    return True


def decision(db,run,action,version,now):
    if action=='recover':
        require(recoverable(run) and run.day==str(now.date()) and run.version==version and
                not settings(db).paused and connected(db,run.kind,now),
                'Reconcile every attempted file and verify the sender before recovery.')
        protected_files(run)
        run.window,run.recovery,run.approved=int(now.timestamp()),True,version
        run.state,run.reason='ready','Owner requested confirmed missing files only'
        log(db,now,'Owner released missing files only',run)
        db.commit()
        return
    require(run and run.day==str(now.date()) and run.state not in TERMINAL and
            not run.sent and run.version==version, 'Report changed. Refresh and review again.')
    if action in ('skip','reject'):
        run.state = 'skipped' if action=='skip' else 'rejected'
        run.payload = None
    else:
        require(run.state in ('ready','held','missed') and run.payload and version, 'Resolve the source issue first')
        protected_files(run)
        if action=='hold':
            run.state,run.approved,run.manual_hold,run.window,run.retry='held','',True,0,False
        elif action in ('approve','send'):
            due = now.replace(hour=9,minute=0,second=0,microsecond=0)
            if action=='send':
                require(connected(db,run.kind,now) and not settings(db).paused and now>=due and
                        0<=now.timestamp()-run.checked<300, 'Refresh first. Immediate delivery requires a fresh, enabled sender.')
                run.window = int(now.timestamp())
            else:
                require(now<due,'The slot passed. Refresh, then choose Send now or Skip.')
            run.approved,run.state,run.manual_hold=run.version,'ready',False
        else:
            raise Blocked('Unsupported decision')
    log(db,now,'Owner · '+action,run)
    db.commit()


def dispatch(db,run,now,provider):
    # Commit intent before I/O. A crash between transport and acknowledgement must not replay.
    db.refresh(run)
    if run.state!='ready' or (run.sent and not run.recovery) or not enabled() or run.day!=str(now.date()):
        return
    cfg = settings(db)
    if cfg.paused or not workday(cfg,now.date()):
        return
    slot = run.window or int(now.replace(hour=9,minute=0,second=0,microsecond=0).timestamp())
    deadline = slot+300
    if (not slot<=now.timestamp()<deadline or (not run.recovery and not 0<=now.timestamp()-run.checked<600)
            or not (run.window or run.retry or now.timestamp()<slot+60)):
        return
    if run.review and run.approved!=run.version:
        return
    expected = fingerprint([RULES,run.id,pins(run.kind),[str(d) for d in coverage(cfg,now.date())],os.getenv('WA_DSU_OWNER_ID')])
    begin = time.monotonic()
    revision, controls = run.revision, cfg.revision
    try:
        require(run.pinned==expected,'Audience or sender changed. Refresh and review.')
        fresh=build(db,run.kind,now.date(),coverage(cfg,now.date()),now)
        require(fingerprint([expected,fresh.evidence,fresh.review])==run.evidence,
                'Source evidence changed. Regenerate and review before sending.')
        require(healthy(run.kind,provider),'Verify the sender and group membership.')
        blobs = protected_files(run)
    except Exception as exc:
        db.rollback()
        db.refresh(run)
        if run.revision!=revision:
            return
        if run.recovery:
            run.state,run.reason,run.recovery='uncertain','Recovery failed verification. Reconcile privately.',False
            run.reconciled=0
            log(db,now,run.reason,run)
            db.commit()
            return
        run.state,run.reason = 'blocked',str(exc) if isinstance(exc,Blocked) else 'Final verification failed'
        run.window,run.retry,run.approved=0,False,''
        run.version,run.payload,run.files,run.metrics,run.review='',None,[],{},[]
        log(db,now,run.reason,run)
        db.commit()
        return
    db.rollback()
    db.refresh(run)
    db.refresh(cfg)
    if run.revision!=revision or cfg.revision!=controls or cfg.paused:
        return
    run.state='sending'
    run.retry,run.reconciled,run.recovery=False,0,False
    log(db,now,'Submission started',run)
    db.commit()
    for i,blob in enumerate(blobs):
        if i<run.sent:
            continue
        db.refresh(cfg)
        db.refresh(run)
        if (cfg.paused or not enabled() or run.state!='sending' or not workday(cfg,now.date())
                or now.timestamp()+time.monotonic()-begin>=deadline):
            run.state='uncertain' if run.sent else 'missed'
            break
        key = run.id+'-'+str(i)
        run.receipts={**run.receipts,key:'uncertain'}
        db.commit()
        try:
            status = provider.send(run.kind,key,run.files[i]['name'],blob)
        except Exception:
            status='uncertain'
        if status!='accepted':
            run.retry=status=='rejected-transient' and not run.sent
            run.state='ready' if run.retry else 'uncertain'
            if status=='rejected-transient':
                run.receipts={**run.receipts,key:'rejected'}
            run.reason='Check sender and reconcile each file' if run.state=='uncertain' else 'Temporary rejection'
            break
        run.sent=i+1
        run.receipts={**run.receipts,key:'accepted'}
        log(db,now,'File '+str(run.sent)+' accepted',run)
        db.commit()
    else:
        run.state,run.payload,run.reason='accepted',None,''
    log(db,now,'Delivery · '+run.state,run)
    db.commit()


def prune(db,now):
    for run in db.query(Run).filter(Run.day<str(now.date()),Run.payload.isnot(None)):
        if run.state not in TERMINAL:
            run.state = 'expired'
        run.payload,run.review,run.metrics=None,[],{}
    db.query(Log).filter(Log.at<int(now.timestamp())-365*86400).delete(synchronize_session=False)
    db.query(Assessment).filter(Assessment.at<int(now.timestamp())-365*86400).delete(synchronize_session=False)
    db.query(Run).filter(Run.day<str(now.date()-timedelta(days=365))).delete(synchronize_session=False)
    db.commit()


def tick(db,now,kind=None):
    cfg = settings(db)
    if kind is None:
        prune(db,now)
    if not workday(cfg,now.date()):
        return
    minute=now.hour*60+now.minute
    if minute<390:
        return
    for key in ([kind] if kind else GROUPS):
        run = init_run(db,key,now.date())
        if run.state in ('sending','accepted','uncertain') and now.timestamp()>=(run.window or int(
                now.replace(hour=9,minute=0,second=0,microsecond=0).timestamp()))+600:
            if run.state=='sending':
                run.state,run.reason='uncertain','Reconcile with the sender. Automatic retries stopped.'
                log(db,now,run.reason,run)
                db.commit()
            if enabled() and run.receipts:
                try:
                    require(run.pinned==fingerprint([RULES,run.id,pins(key),[str(d) for d in coverage(cfg,now.date())],os.getenv('WA_DSU_OWNER_ID')]))
                    data=Gateway().call('receipts',dict(**pins(key),keys=list(run.receipts)))
                    known=dict(run.receipts)
                    for ident,old in run.receipts.items():
                        receipt=data.get(ident)
                        if receipt=='delivered' or receipt=='accepted' and old!='delivered' or receipt=='rejected' and old=='uncertain':
                            known[ident]=receipt
                    if known!=run.receipts:
                        log(db,now,'File receipts reconciled',run)
                    run.receipts=known
                    if all(data.get(ident) in ('delivered','accepted','rejected') for ident in known):
                        run.reconciled=int(now.timestamp())
                    run.sent=sum(status in ('accepted','delivered') for status in known.values())
                    if run.sent==len(run.files) and run.sent:
                        run.state,run.reason,run.payload='accepted','',None
                    if run.sent==len(run.files) and run.sent and all(v=='delivered' for v in known.values()):
                        run.state='delivered'
                        log(db,now,'Delivery receipts verified',run)
                    db.commit()
                except Exception:
                    db.rollback()
        if run.state in TERMINAL:
            continue
        if run.phase<390:
            run.phase=390
            log(db,now,'Preflight · '+('sender configured' if configured() else 'sender setup required'),run)
            db.commit()
        phases = [420,480,510,535] if key=='exceptions' else [480,510,535]
        phase = max([p for p in phases if p<=minute],default=0)
        if phase>run.phase and minute<540:
            prepare(db,key,now,phase)
            db.refresh(run)
        if minute>=540:
            window=300 if run.retry or run.window else 60
            if now.timestamp()>=(run.window or int(now.replace(hour=9,minute=0,second=0,microsecond=0).timestamp()))+window:
                if run.state=='ready':
                    run.state='uncertain' if run.recovery else 'missed'
                    log(db,now,'Slot missed · owner action required',run)
                    db.commit()
            else:
                dispatch(db,run,now,Gateway())


def scheduled(kind):
    owner=os.getenv('WA_DSU_OWNER_ID','')
    if not owner.isdigit():
        return
    try:
        with SessionLocal() as db:
            now=datetime.now(IST)
            if kind=='performance':
                prune(db,now)
            account=db.get(Account,1)
            if not (owner_ok(db.get(User,int(owner))) and account and account.is_active and account.name.strip().upper()=='DSU'):
                return
            if kind=='inbox':
                from backend.services.wa_assistant import poll
                probe(db,now)
                alert_owner(db,now,Gateway())
                poll(db,now)
            else:
                tick(db,now,kind)
    except Exception as exc:
        logger.warning('DSU %s job stopped safely (%s)',kind,type(exc).__name__)
