"""Central DSU delivery calendar and private failure monitor, independent of the sender."""
from datetime import datetime, timedelta, time
from email.message import EmailMessage
import hashlib
import logging
import os
import smtplib
import ssl
from sqlalchemy import Boolean, Column, Date, ForeignKey, Integer, String, select
from backend.db.database import Base, SessionLocal
from backend.db.models import Account, User
from backend.routes.whatsapp_scheduler import Delivery, IST

log = logging.getLogger(__name__)


class Series(Base):
    __tablename__ = 'insightdesk_wa_series'
    id = Column(String, primary_key=True)
    account_id = Column(Integer, ForeignKey('accounts.id'), nullable=False)
    owner_id = Column(Integer, ForeignKey('users.id'), nullable=False)
    destination = Column(String, nullable=False)
    key_hash = Column(String, nullable=False)
    starts = Column(Date, nullable=False)
    enabled = Column(Boolean, nullable=False, default=True)
    alerted = Column(Date)


def delivery_id(series_id, day):
    return hashlib.sha256((series_id + '/' + day.isoformat()).encode()).hexdigest()


def names(day):
    stamp = day.strftime('%d-%b-%Y')
    return ['DSU_' + name + '_' + stamp + ext for name,ext in (
        ('Daily_Escalation','.png'), ('Unattempted_Above_24Hrs','.xlsx'),
        ('Disposition_Review','.xlsx'), ('Junk_Analysis','.xlsx'))]


def notify(address, day, job):
    msg = EmailMessage()
    msg['Subject'] = f'DSU WhatsApp delivery needs review | {day:%d %b %Y}'
    msg['From'] = os.environ.get('SMTP_FROM') or os.environ['SMTP_USER']
    msg['To'] = address
    msg.set_content(f'The 9 AM IST delivery to {job.destination} was not fully confirmed. '
                    f'InsightDesk shows {job.sent} of 4 attachments accepted. Status was {job.state}. '
                    'Check the group before resending. Check the audit, sender PC and WhatsApp connection.')
    host, port = os.environ['SMTP_HOST'], int(os.environ.get('SMTP_PORT',587))
    ctx = ssl.create_default_context()
    client = smtplib.SMTP_SSL(host,port,timeout=15,context=ctx) if port==465 else smtplib.SMTP(host,port,timeout=15)
    with client as smtp:
        if port!=465:
            smtp.starttls(context=ctx)
        smtp.login(os.environ['SMTP_USER'],os.environ['SMTP_PASS'])
        smtp.send_message(msg)


def reconcile(db, series, now, alert=notify):
    today = now.date()
    if not series.enabled or (db.scalar(select(Account.name).where(Account.id==series.account_id)) or '').strip().upper()!='DSU':
        return
    for offset in range(8):
        day = today + timedelta(days=offset)
        if day < series.starts or day.weekday()==6:
            continue
        ident = delivery_id(series.id,day)
        due = int(datetime.combine(day,time(9),tzinfo=IST).timestamp())
        job = db.get(Delivery,ident)
        if not job:
            job = Delivery(id=ident,account_id=series.account_id,destination=series.destination,
                           attachments=names(day),key_hash=series.key_hash,fixed=False,
                           state='scheduled',due=due,sent=0,updated=int(now.timestamp()))
            db.add(job)
            db.flush()
        if (offset==0 and now.timestamp()>=due+300 and series.alerted!=day
                and job.state!='cancelled' and not (job.state=='sent' and job.sent==4)):
            owner = db.query(User).filter_by(id=series.owner_id,is_active=True).one()
            alert(owner.email,day,job)
            series.alerted=day


def tick():
    with SessionLocal.begin() as db:
        for series in db.query(Series).filter_by(enabled=True).with_for_update(skip_locked=True):
            reconcile(db,series,datetime.now(IST))
