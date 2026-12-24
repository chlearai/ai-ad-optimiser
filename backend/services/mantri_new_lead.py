"""Read only the pinned LEADS META tab. Persist IDs and times, never contact data."""
import hashlib
import re
from uuid import uuid4
from datetime import datetime, timedelta, timezone
from collections import Counter

IST = timezone(timedelta(hours=5, minutes=30))

from sqlalchemy import Column, Integer, JSON
from backend.db.database import Base, SessionLocal
from backend.db.mini_robos_models import RoboAgent, RoboAgentVersion, RoboRun, utcnow
from backend.services.mantri_sheets import LEAD_TAB, SPREADSHEET_ID, sheets_client

SLUG = "mantri-new-lead-agent"
PROMPT = """Five minutes after each new complete row appears in LEADS META, send one WhatsApp text to the pinned internal sales group.
🔔 *Hey Team, We’ve Got a New Lead! | Mantri Webcity*
📊 *Lead #{NN} today* (reset at midnight IST)

Name: {F}
Mobile number: {G}
Email Id: {H}"""
RULE = "Start the timer on first observation of F, G and H. Skip existing rows and duplicate submission IDs."


class Watch(Base):
    __tablename__ = "mantri_sheet_watch"
    id = Column(Integer, primary_key=True)
    entries = Column(JSON, nullable=False)


def install(db, agent):
    Watch.__table__.create(db.get_bind(), checkfirst=True)
    db.flush()
    latest = db.query(RoboAgentVersion).filter_by(agent_id=agent.id, status="published").order_by(
        RoboAgentVersion.version.desc()).first()
    if latest and latest.prompt == PROMPT:
        return
    if latest and latest.author != "system":
        return
    # Keep audit history while retiring the original system version.
    if latest:
        latest.status = "retired"
    db.add(RoboAgentVersion(agent_id=agent.id, version=1 if not latest else latest.version+1,
                            prompt=PROMPT, rules=[RULE], status="published", author="system", published_at=utcnow()))


def read_rows():
    result = sheets_client(None).values().batchGetByDataFilter(
        spreadsheetId=SPREADSHEET_ID, body={"dataFilters":[{"gridRange":{
            "sheetId":LEAD_TAB, "startColumnIndex":0, "endColumnIndex":11}}],
            "valueRenderOption":"FORMATTED_VALUE"}).execute(num_retries=1)
    rows = result["valueRanges"][0]["valueRange"]["values"]
    if rows[0][5:8] != ["full_name","phone_number","email"] or rows[0][10] != "Meta submission ID":
        raise ValueError("Unexpected sheet layout")
    return [row[5:11]+['']*max(0,11-len(row))+row[:1] for row in rows[1:] if row]


def messages(rows, numbered=False):
    timestamps = {}
    output = {}
    for row in rows:
        name, phone, email, _, _, tag = [" ".join(str(v).split()) for v in (row+[""]*6)[:6]]
        phone = re.sub(r"^p:\s*", "", phone, flags=re.I)
        if not (name and phone and email):
            continue
        identity = ("meta:" + tag.removeprefix("l:")) if tag else "contact:" + repr((name,phone,email))
        key = hashlib.sha256(identity.encode()).hexdigest()
        if numbered:
            try:
                stamp = datetime.fromisoformat(row[6].replace("Z","+00:00"))
                timestamps[key] = stamp.astimezone(IST) if stamp.tzinfo else stamp.replace(tzinfo=IST)
            except (IndexError, ValueError, AttributeError):
                timestamps[key] = utcnow().astimezone(IST)
        output[key] = f"Name: {name}\nMobile number: {phone}\nEmail Id: {email}"
    if numbered:
        counts = Counter()
        for key in sorted(timestamps, key=timestamps.get):
            day = timestamps[key].date().isoformat()
            counts[day] += 1
            output[key] = dict(text=output[key], day=day, number=counts[day])
    return output


def observe(previous, current, now):
    state = dict(previous or {})
    for key in current:
        state.setdefault(key, 0 if previous is None else now+300)
    return state


def record(db, agent, count=0, error=None, message=None):
    now = utcnow()
    db.add(RoboRun(id=str(uuid4()), agent_id=agent.id, started_at=now, finished_at=now,
                   status="failed" if error else "succeeded", output_count=count,
                   error=error, message=message))


def scan():
    with SessionLocal() as db:
        agent = db.query(RoboAgent).filter_by(slug=SLUG).one_or_none()
        if not agent or agent.paused:
            return
        try:
            current = messages(read_rows())
            watch = db.query(Watch).filter_by(id=1).with_for_update().one_or_none()
            now = utcnow()
            state = observe(watch.entries if watch else None, current, now.timestamp())
            if not watch:
                db.add(Watch(id=1,entries=state))
                record(db,agent,message=f"Sheet connected. Excluded {len(current)} existing submissions.")
            elif watch.entries != state:
                watch.entries = state
            db.commit()
        except Exception:
            db.rollback()
            record(db,agent,error="Unable to read LEADS META or save the checkpoint")
            db.commit()


def poll(db, agent, accepted, failed):
    watch = db.query(Watch).filter_by(id=1).with_for_update().one_or_none()
    if not watch:
        return {"state":"starting"}
    state = dict(watch.entries)
    now = utcnow()
    ack = [k for k in set(accepted) if state.get(k) and state[k] <= now.timestamp()]
    for key in ack:
        state[key] = 0
    if ack:
        watch.entries = state
        record(db,agent,len(ack),message="WhatsApp bridge accepted sheet notifications")
    if failed:
        record(db,agent,error="WhatsApp send needs review")
    last = db.query(RoboRun).filter_by(agent_id=agent.id).order_by(RoboRun.started_at.desc()).first()
    if not last or last.started_at.replace(tzinfo=now.tzinfo) < now-timedelta(hours=1):
        record(db,agent,message="Sheet sender connected")
    due = [k for k,v in state.items() if v and v <= now.timestamp()]
    db.commit()
    current = messages(read_rows(), numbered=True) if due else {}
    return {"state":"active", "tracked":len(state), "pending":sum(bool(v) for v in state.values()),
            "rows":[{"id":k,**current[k]} for k in due if k in current][:25]}
