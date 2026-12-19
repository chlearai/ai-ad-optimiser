"""DSU only. The hosted worker is independent of the legacy Windows manifest queue."""
import base64
import json
import logging
import os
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


class Log(Base):
    __tablename__ = 'wa_dsu_log'
    id = Column(Integer, primary_key=True)
    at = Column(Integer, nullable=False, index=True)
    subject = Column(String, nullable=False)
    event = Column(String, nullable=False)
    version = Column(String, default='')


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
        run.state = 'held' if run.approved!=run.version and (run.review or run.approved=='hold') else 'ready'
    if previous!=run.state or phase==510:
        log(db,now,TITLES[kind]+' · '+run.state,run)
    db.commit()


def decision(db,run,action,version,now):
    require(run and run.day==str(now.date()) and run.state not in TERMINAL and
            not run.sent and run.version==version, 'Report changed. Refresh and review again.')
    if action in ('skip','reject'):
        run.state = 'skipped' if action=='skip' else 'rejected'
        run.payload = None
    else:
        require(run.state in ('ready','held','missed') and run.payload and version, 'Resolve the source issue first')
        protected_files(run)
        if action=='hold':
            run.state,run.approved='held','hold'
        elif action in ('approve','send'):
            due = now.replace(hour=9,minute=0,second=0,microsecond=0)
            if action=='send':
                require(enabled() and not settings(db).paused and now>=due and
                        0<=now.timestamp()-run.checked<300, 'Refresh first. Immediate delivery requires a fresh, enabled sender.')
                run.window = int(now.timestamp())
            else:
                require(now<due,'The slot passed. Refresh, then choose Send now or Skip.')
            run.approved,run.state=run.version,'ready'
        else:
            raise Blocked('Unsupported decision')
    log(db,now,'Owner · '+action,run)
    db.commit()


def dispatch(db,run,now,provider):
    # Commit intent before I/O. A crash between transport and acknowledgement must not replay.
    db.refresh(run)
    if run.state!='ready' or run.sent or not enabled() or run.day!=str(now.date()):
        return
    cfg = settings(db)
    if cfg.paused or not workday(cfg,now.date()):
        return
    slot = run.window or int(now.replace(hour=9,minute=0,second=0,microsecond=0).timestamp())
    if not slot<=now.timestamp()<slot+300 or not 0<=now.timestamp()-run.checked<600:
        return
    if run.review and run.approved!=run.version:
        return
    expected = fingerprint([RULES,run.id,pins(run.kind),[str(d) for d in coverage(cfg,now.date())],os.getenv('WA_DSU_OWNER_ID')])
    import time
    begin = time.monotonic()
    try:
        require(run.pinned==expected and provider.identity(run.kind))
        blobs = protected_files(run)
    except Exception:
        run.state,run.reason = 'blocked','Verify sender, group membership and attachments'
        log(db,now,run.reason,run)
        db.commit()
        return
    run.state='sending'
    log(db,now,'Submission started',run)
    db.commit()
    for i,blob in enumerate(blobs):
        db.refresh(cfg)
        db.refresh(run)
        if (cfg.paused or not enabled() or run.state!='sending' or not workday(cfg,now.date())
                or now.timestamp()+time.monotonic()-begin>=slot+300):
            run.state='uncertain' if run.sent else 'missed'
            break
        key = run.id+'-'+str(i)
        try:
            status = provider.send(run.kind,key,run.files[i]['name'],blob)
        except Exception:
            status='uncertain'
        if status!='accepted':
            run.state='ready' if status=='rejected-transient' and not run.sent else 'uncertain'
            run.reason='Check sender and reconcile each file' if run.state=='uncertain' else 'Temporary rejection'
            break
        run.sent=i+1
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
        if run.state in ('sending','accepted') and now.timestamp()>=(run.window or int(
                now.replace(hour=9,minute=0,second=0,microsecond=0).timestamp()))+600:
            if run.state=='sending':
                run.state,run.reason='uncertain','Reconcile with the sender. Automatic retries stopped.'
                log(db,now,run.reason,run)
                db.commit()
            elif enabled():
                try:
                    data=Gateway().call('receipts',dict(**pins(key),keys=[run.id+'-'+str(i) for i in range(run.sent)]))
                    if all(data.get(run.id+'-'+str(i))=='delivered' for i in range(run.sent)) and run.sent>0:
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
            if now.timestamp()>=(run.window or int(now.replace(hour=9,minute=0,second=0,microsecond=0).timestamp()))+300:
                if run.state=='ready':
                    run.state='missed'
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
            if not (owner_ok(db.get(User,int(owner))) and account and account.name.strip().upper()=='DSU'):
                return
            if kind=='inbox':
                from backend.services.wa_assistant import poll
                poll(db,now)
            else:
                tick(db,now,kind)
    except Exception as exc:
        logger.warning('DSU %s job stopped safely (%s)',kind,type(exc).__name__)
