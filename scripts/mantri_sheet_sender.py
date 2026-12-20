"""Windows WhatsApp bridge worker. Run once per minute, without overlapping runs.
Set MANTRI_BRIDGE_DB, MANTRI_GROUP_NAME and MANTRI_GROUP_JID locally.
Supply SNAPSHOT_KEY from protected storage and configure its SHA-256 digest
as MANTRI_SNAPSHOT_HASH on the server. Preserve the local SQLite journal.
Never accept a destination from the server.
"""
import os, sqlite3, sys, time
from pathlib import Path
import requests

from datetime import date, datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))
HEADER = "🔔 *Hey Team, We’ve Got a New Lead! | Mantri Webcity*"


def format_alert(row, test=False):
    day = date.fromisoformat(row["day"])
    label = "today" if day == datetime.now(IST).date() else "on " + day.strftime("%d %b")
    counter = f"📊 *Lead #{row['number']:02d} {label}*"
    if test:
        counter += "  ·  *TEST*"
    return HEADER + "\n" + counter + "\n\n" + row["text"]

ROOT = Path(__file__).resolve().parent
STORE = Path(os.environ["MANTRI_BRIDGE_DB"]).resolve()
GROUP = os.environ["MANTRI_GROUP_NAME"]
JID = os.environ["MANTRI_GROUP_JID"]
URL = "https://ai-ad-optimiser-production-dd12.up.railway.app/api/mini-robos/mantri-new-lead/poll"


def verify():
    with sqlite3.connect(STORE.as_uri()+"?mode=ro",uri=True) as db:
        if db.execute("select jid from chats where name=? and jid like '%@g.us'",(GROUP,)).fetchall()!=[(JID,)]:
            raise RuntimeError("Group mismatch")


def poll(session, accepted=(), failed=False):
    response = session.post(URL, headers={"X-Mantri-Sender":os.environ["SNAPSHOT_KEY"]},
                            json={"accepted":list(accepted),"failed":failed},
                            timeout=25,allow_redirects=False)
    response.raise_for_status()
    return response.json()


def run(session,db):
    verify()
    db.execute("create table if not exists journal (id text primary key,state text)")
    data=poll(session)
    if data["state"]=="paused":
        return "paused"
    if data["state"]!="active" or "tracked" not in data:
        raise RuntimeError("Sheet unavailable")
    accepted=[]
    failed=False
    for row in data["rows"]:
        key=row["id"]
        lines=row["text"].splitlines()
        if len(lines)!=3 or not all(v.startswith(p) for v,p in zip(lines,("Name: ","Mobile number: ","Email Id: "))):
            raise ValueError("Invalid text")
        prior=db.execute("select state from journal where id=?",(key,)).fetchone()
        if prior:
            if prior[0]=="sent":
                accepted.append(key)
            else:
                failed=True
            continue
        verify()
        db.execute("insert into journal values(?,'uncertain')",(key,))
        db.commit()
        try:
            result=session.post("http://127.0.0.1:8080/api/send",json={"recipient":JID,"message":format_alert(row)},
                                timeout=40,allow_redirects=False)
        except requests.ConnectionError as exc:
            if "Failed to establish a new connection" in str(exc):
                db.execute("delete from journal where id=?",(key,))
                db.commit()
            raise
        if result.status_code!=200 or result.json().get("success") is not True:
            failed=True
            continue
        db.execute("update journal set state='sent' where id=?",(key,))
        db.commit()
        accepted.append(key)
    if accepted or failed:
        poll(session,accepted,failed)
    if failed:
        raise RuntimeError("Check uncertain delivery")
    return "active"


if __name__=="__main__":
    try:
        with requests.Session() as session, sqlite3.connect(ROOT/"sheet-journal.sqlite") as db:
            session.trust_env=False
            start=time.monotonic()
            for offset in (0, 15, 30, 45):
                if offset and "--once" in sys.argv:
                    break
                time.sleep(max(0,start+offset-time.monotonic()))
                print(run(session,db),flush=True)
    except Exception as exc:
        print(type(exc).__name__)
        sys.exit(1)
