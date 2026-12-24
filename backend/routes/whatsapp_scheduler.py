"""InsightDesk admin scheduling. Files and address-book IDs stay on the sender PC."""
import hashlib
import secrets
import time
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Header, HTTPException, Response
from pydantic import BaseModel
from sqlalchemy import Column, String, Integer, JSON, Boolean, ForeignKey
from backend.db.database import Base, get_db
from backend.db.models import Account
from backend.routes.auth import get_current_user_required

router = APIRouter(prefix="/api/wa-scheduler", tags=["InsightDesk"])
IST = timezone(timedelta(hours=5, minutes=30))


class Delivery(Base):
    __tablename__ = "insightdesk_wa_delivery"
    id = Column(String, primary_key=True)
    account_id = Column(Integer, ForeignKey("accounts.id"), nullable=False)
    destination = Column(String, nullable=False)
    attachments = Column(JSON, nullable=False)
    key_hash = Column(String, nullable=False)
    fixed = Column(Boolean, nullable=False)
    state = Column(String, nullable=False)
    due = Column(Integer)
    sent = Column(Integer, default=0)
    updated = Column(Integer, nullable=False)
    operator = Column(Integer)


def admin(user=Depends(get_current_user_required)):
    if user.role not in ("admin", "superadmin"):
        raise HTTPException(403, "Administrator access required")
    return user


@router.get("")
def deliveries(response: Response, user=Depends(admin), db=Depends(get_db)):
    response.headers["Cache-Control"] = "private, no-store"
    from backend.services.wa_recurring import Series
    cloud_keys={key for key, in db.query(Series.key_hash).filter_by(account_id=1,enabled=True)}
    rows = db.query(Delivery, Account.name).join(Account, Account.id == Delivery.account_id)
    now = time.time()
    return [dict(id=d.id, account=name, accountId=d.account_id, group=d.destination,
                 files=d.attachments, fixed=d.fixed, due=d.due, sent=d.sent,
                 updated=d.updated, state=("Check sender" if d.due and now>d.due+360
                    and d.state in ("scheduled","sending") else d.state),
                 cloud=d.account_id==1 and d.key_hash in cloud_keys)
            for d,name in rows.order_by(Delivery.updated.desc())]


class Change(BaseModel):
    account_id: int
    when: str | None = None


@router.post("/{ident}/schedule")
def schedule(ident: str, request: Change, user=Depends(admin), db=Depends(get_db)):
    now = int(time.time())
    due = None
    if request.when is not None:
        try:
            due = int(datetime.strptime(request.when, "%Y-%m-%dT%H:%M").replace(tzinfo=IST).timestamp())
        except ValueError:
            raise HTTPException(400, "Choose a date and time in IST")
        if not now+60 <= due <= now+30*86400:
            raise HTTPException(400, "Choose a time at least one minute ahead and within 30 days")
    query = db.query(Delivery).filter_by(id=ident, account_id=request.account_id, fixed=False,
                                        state="ready" if due else "scheduled")
    if due:
        query = query.filter(Delivery.updated >= now-180)
    else:
        query = query.filter(Delivery.due > now)
    if query.update(dict(due=due, state="scheduled" if due else "cancelled",
                         updated=now, operator=user.id)) != 1:
        raise HTTPException(409, "Refresh the queue and check the sender connection or job status")
    db.commit()
    return {"ok":True}


class Status(BaseModel):
    state: str
    count: int


@router.post("/{ident}/sender")
def sender(ident: str, event: Status, response: Response, x_delivery_key: str = Header(...),
           db=Depends(get_db)):
    response.headers["Cache-Control"]="no-store"
    if ident.startswith(("chlear-mis-", "chlear-dsi-mis-")):
        from backend.services.chlear_mis import bundle
        return bundle(db, x_delivery_key, ident, event.state)
    job = db.query(Delivery).filter_by(id=ident).with_for_update().first()
    if not job or not secrets.compare_digest(job.key_hash,hashlib.sha256(x_delivery_key.encode()).hexdigest()):
        raise HTTPException(403, "Invalid sender")
    now=int(time.time())
    if event.state=='bundle':
        from backend.services.wa_recurring import Series, delivery_id, names
        from backend.dsu_cloud.service import read
        today=datetime.now(IST).date()
        series=db.query(Series).filter_by(account_id=job.account_id,enabled=True,
            key_hash=job.key_hash,destination=job.destination).one_or_none()
        if (not series or series.account_id!=1 or today.weekday()==6 or today<series.starts
                or ident!=delivery_id(series.id,today) or job.attachments!=names(today)
                or job.state!='scheduled' or not job.due-360<=now<job.due+300):
            raise HTTPException(409,'Delivery unavailable')
        data=read(db,today.isoformat())
        if not data:
            raise HTTPException(409,'Report pending')
        return dict(state='scheduled',due=job.due,**data)
    if event.state=="waiting":
        if job.state=="ready":
            job.updated=now
            db.commit()
        return dict(state=job.state,due=job.due)
    if event.state=="claim":
        if job.fixed or job.state!="scheduled" or not job.due <= now < job.due+300:
            raise HTTPException(409,"Unavailable")
        job.state="sending"
        job.updated=now
        db.commit()
        return {"state":"claimed"}
    if (job.state not in ("scheduled","sending") or not job.due or now<job.due
        or event.state not in ("sent","review","expired","sending")
        or not job.sent<=event.count<=len(job.attachments)
        or (event.state=="sent" and event.count!=len(job.attachments))
        or (event.state=="expired" and now<job.due+300)
        or (job.state=="scheduled" and not job.fixed and event.state!="expired")):
        raise HTTPException(409,"Invalid update")
    job.sent=event.count
    job.state=event.state
    job.updated=now
    db.commit()
    return {"state":event.state}
