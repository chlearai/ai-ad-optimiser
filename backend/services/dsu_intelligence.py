"""DSU paid-lead cohort and read-only LeadSquared activity evidence."""
import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from html import unescape
from threading import BoundedSemaphore
from urllib.parse import urlparse

import requests

from backend.db.models import LeadSquaredLead
from backend.services import dsu_data as dsu
from backend.services.lsq_mirror import _get_lsq_credentials, _report_lead_course, shared_paid_source

IST = timezone(timedelta(hours=5, minutes=30))
_slots = BoundedSemaphore(3)


def instant(value):
    text = str(value or "").strip()
    if len(text) < 16:
        return None
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        try:
            dt = datetime.strptime(text, "%d-%m-%Y %H:%M")
        except ValueError:
            return None
    return (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).astimezone(IST)


def clean(value):
    if not isinstance(value, str):
        return ""
    text = re.sub(r"<[^>]*>", " ", unescape(value))
    text = re.sub(r"https?://\S+|\S+@\S+|(?:\+?\d[\s().-]*){9,}", "[redacted]", text)
    return " ".join(text.split())[:800]


def intelligence_inception(account_id):
    if account_id == 2:
        from backend.services.dsi_data import DSI_INCEPTION
        return DSI_INCEPTION
    return dsu.DSU_SEASON_START


def paid(row, account_id=1):
    sources = {(v or "").strip().upper() for v in (row.source, row.student_source)}
    tag = shared_paid_source(row.source, row.student_source)
    if sources & dsu.EXCLUDED_SOURCES or not row.prospect_id:
        return None
    if account_id == 2:
        from backend.services.dsi_data import dsi_lead_platform, APPLICATION_SUBMITTED_STATUSES
        platform = dsi_lead_platform({"source": row.source, "student_source": row.student_source})
        if not platform:
            return None
    else:
        APPLICATION_SUBMITTED_STATUSES = dsu.APPLICATION_SUBMITTED_STATUSES
        platform = "meta" if tag == "CHL-META" else "google"
    if account_id != 2 and not tag and not any(s.startswith(("GGL-", "GGL_")) or s in {"GGL", "GOOGLE", "GOOGLE ADS"} for s in sources):
        return None
    course = _report_lead_course(row, account_id == 2, include_meta=True)
    if course is None:
        return None
    if account_id != 2 and course in ("Direct Traffic", "GGL-DSAT"):
        course = "B.Tech"
    try:
        raw = json.loads(row.raw_json or "{}") or {}
    except ValueError:
        raw = {}
    created = instant(raw.get("CreatedOn"))
    status = clean(row.application_status)
    return dict(id=row.prospect_id, program=course or "Unmapped",
                source=platform.title(),
                campaign=row.source_campaign or "Unassigned",
                date=row.created_on, created=created.isoformat() if created else None,
                stage=clean(raw.get("ProspectStage") or row.student_stage),
                application=status, submitted=status.lower() in APPLICATION_SUBMITTED_STATUSES)


def report(db, start, end, account_id=1):
    rows = db.query(LeadSquaredLead).filter(
        LeadSquaredLead.account_id == account_id, LeadSquaredLead.created_on.between(start, end)
    ).order_by(LeadSquaredLead.synced_at.desc()).all()
    leads = {}
    for row in rows:
        item = paid(row, account_id)
        if item:
            leads.setdefault(item["id"], item)
    spend = {"Google": None, "Meta": None}
    if account_id == 2:
        from backend.services import dsi_data
        try:
            spend["Google"] = dict(dsi_data._dsi_google_by_course(start, end, require_live=True))
        except Exception:
            pass  # Keep unavailable Google spend distinct from zero.
        meta, _, error = dsi_data._dsi_meta_by_course(start, end)
        targets = dsi_data.DSI_T4_TARGETS
    else:
        try:
            spend["Google"] = dsu._fetch_dsu_season_spend_by_course(start, end)
        except dsu.DsuSeasonSpendUnavailable:
            pass
        try:
            meta, _, error = dsu._dsu_meta_by_course(start, end)
        except Exception:
            meta, error = {}, "Meta unavailable"
        targets = {c["key"]: c["target"] for c in dsu.CAMPUS4_COURSES + dsu.CAMPUS3_COURSES}
    if not error:
        spend["Meta"] = dict(meta)
    return dict(leads=sorted(leads.values(), key=lambda x: x["created"] or x["date"], reverse=True),
                spend=spend, targets=targets,
                asOf=datetime.now(IST).isoformat())


def unpack(activity):
    fields = dict(activity)
    for key in ("Data", "Fields", "ActivityFields"):
        block = activity.get(key) or {}
        if isinstance(block, list):
            block = {p.get("Key"): p.get("Value") for p in block if isinstance(p, dict)}
        if isinstance(block, dict):
            fields.update({k: v for k, v in block.items() if v})
    # LSQ Data/ActivityFields can repeat these in localized display format.
    for key in ("CreatedOn", "EventCode", "EventName"):
        if activity.get(key):
            fields[key] = activity[key]
    return fields


def ncx_text(value, kind):
    try:
        obj = json.loads(value) if isinstance(value, str) else value
    except ValueError:
        return ""
    if not isinstance(obj, dict):
        return ""
    if kind == "Quality":
        return " · ".join(filter(None, (clean(obj.get("mx_CustomObject_82")),
                                       clean(obj.get("mx_CustomObject_84")))))
    # Only return transcript text, never recording links or connector metadata.
    lines = str(obj.get("mx_CustomObject_81") or "").splitlines()
    return "\n".join(filter(None, (clean(line) for line in lines)))[:12000]


def evidence(activity):
    f = unpack(activity)
    name = str(f.get("EventName") or "").lower().strip()
    codes = {"21": "Inbound", "22": "Outbound", "210": "Feedback",
             "262": "Quality", "263": "Transcript", "3001": "Assignment", "3002": "Stage"}
    kind = codes.get(str(f.get("EventCode")))
    name = name.removesuffix(" activity")
    if kind is None and name == "call feedback":
        kind = "Feedback"
    elif not kind and name in {"outbound phone call", "outbound call", "outgoing call", "phone call outbound", "call outbound"}:
        kind = "Outbound"
    elif not kind and name in {"inbound phone call", "inbound call", "incoming call", "phone call inbound", "call inbound"}:
        kind = "Inbound"
    elif not kind and name in {"note", "note added", "notes", "added note"}:
        kind = "Note"
    if not kind:
        return None
    at = instant(f.get("CreatedOn"))
    feedback = kind == "Feedback"
    follow = instant(f.get("mx_Custom_1")) if feedback else None
    remarks = list(dict.fromkeys(clean(f.get(key)) for key in (
        "ActivityEvent_Note", "ActivityEventNote", "Notes", "Note", "Remarks",
        "CallRemarks", "mx_Remarks", "mx_Call_Remarks", "NotableEventDescription")))
    reasons = [clean(f.get(k)) for k in ("mx_Custom_6", "mx_Custom_7")] if feedback else []
    status = clean(f.get("mx_Custom_2") if feedback else f.get("CallStatus") or f.get("StatusCode") or f.get("CallStatusName"))
    outcome = clean(f.get("mx_Custom_3")) if feedback else ""
    seconds = None
    if kind in ("Inbound", "Outbound"):
        # DSU embeds phone numbers, recording URLs and IDs in ActivityEvent_Note.
        # It is a telephony payload, not a counsellor's free-text note.
        remarks = []
        status = clean(f.get("mx_Custom_7")) or status or clean(f.get("Status"))
        duration = str(f.get("Duration") if f.get("Duration") is not None else f.get("mx_Custom_3"))
        if re.fullmatch(r"\d{1,7}", duration):
            seconds = int(duration)
    elif kind == "Assignment":
        status = clean(str(f.get("CurrentOwner") or "").split(" (")[0])
        remarks = []
    elif kind == "Stage":
        status, outcome = clean(f.get("PreviousStage")), clean(f.get("CurrentStage"))
        remarks = [clean(f.get("Comment"))]
    elif kind in ("Transcript", "Quality"):
        status = ""
        remarks = [ncx_text(f.get("mx_Custom_1"), kind)]
    elif feedback:
        remarks.extend(clean(f.get(k)) for k in ("mx_Custom_4", "mx_Custom_5"))
    return dict(kind=kind, seconds=seconds, at=at.isoformat() if at else None, author=clean(f.get("CreatedByName")),
                status=status, outcome=outcome, reason=" / ".join(filter(None, reasons)),
                note=" · ".join(filter(None, remarks)), follow=follow.isoformat() if follow else None)


def contact_fields(lead):
    def value(key):
        return str(lead.get(key) or "").strip()
    name = " ".join(filter(None, (value("FirstName"), value("LastName"))))
    return dict(name=name or value("ProspectName"), mobile=value("Mobile") or value("Phone"),
                email=value("EmailAddress"))


def history(credentials, pid, *, include_contact=False, submitted_statuses=dsu.APPLICATION_SUBMITTED_STATUSES):
    key, secret, base = credentials
    result = dict(id=pid, complete=False, events=[], profile=False)
    if not (key and secret and base and urlparse(base).scheme == "https"
            and (urlparse(base).hostname or "").endswith(".leadsquared.com")):
        return result
    headers = {"x-LSQ-AccessKey": key, "x-LSQ-SecretKey": secret}
    with _slots, requests.Session() as session:
        session.headers.update(headers)
        try:
            r = session.get(base + "/LeadManagement.svc/Leads.GetById",
                            params={"id": pid}, timeout=(3, 6), allow_redirects=False)
            r.raise_for_status()
            lead = r.json()[0]
            if str(lead.get("ProspectID", "")).lower() == pid.lower():
                if include_contact:
                    result["contact"] = contact_fields(lead)
                stage = clean(lead.get("ProspectStage") or lead.get("Stage") or lead.get("mx_Student_Stage"))
                result.update(profile=bool(stage), stage=stage, owner=clean(lead.get("OwnerIdName") or lead.get("OwnerName")),
                              callStatus=clean(lead.get("mx_Call_Status")), leadNote=clean(lead.get("mx_Call_Feedback")))
                submitted_at = str(lead.get("mx_Application_Submitted_Date") or "").strip()
                if submitted_at:
                    submitted = instant(submitted_at)
                    result["submittedDate"] = submitted.isoformat() if submitted else clean(submitted_at)
                if lead.get("mx_Application_Status"):
                    status = clean(lead["mx_Application_Status"])
                    result.update(application=status, submitted=status.lower() in submitted_statuses)
        except (requests.RequestException, ValueError, TypeError, KeyError, IndexError, AttributeError):
            pass
        seen = set()
        try:
            # DSU's API counts raw rows (including repeated IDs) in Offset.
            offset = 0
            for _ in range(100):
                r = session.post(base + "/ProspectActivity.svc/Retrieve", params={"leadId": pid},
                                 json={"Paging": {"Offset": str(offset), "RowCount": "50"}},
                                 timeout=(3, 8), allow_redirects=False)
                r.raise_for_status()
                payload = r.json()
                batch = payload["ProspectActivities"]
                if not isinstance(batch, list):
                    break
                count = payload.get("RecordCount")
                for act in batch:
                    if str(act.get("RelatedProspectId") or pid).lower() != pid.lower():
                        return result
                    uid = act.get("Id") or json.dumps(act, sort_keys=True)
                    if uid in seen:
                        continue
                    seen.add(uid)
                    item = evidence(act)
                    if item:
                        result["events"].append(item)
                offset += len(batch)
                if (count is not None and offset >= int(count)) or (count is None and len(batch) < 50):
                    result["complete"] = True
                    break
                if not batch:
                    break
        except (requests.RequestException, ValueError, TypeError, KeyError, AttributeError):
            pass
        # Standalone notes are context, never proof of a call or its outcome.
        try:
            r = session.post(base + "/LeadManagement.svc/RetrieveNote",
                             json={"Parameter": {"RelatedId": pid},
                                   "Paging": {"PageIndex": 1, "PageSize": 50},
                                   "Sorting": {"ColumnName": "CreatedOn", "Direction": "1"}},
                             timeout=(3, 6), allow_redirects=False)
            r.raise_for_status()
            notes = r.json()["List"] or []
            if not isinstance(notes, list):
                raise ValueError("Invalid note list")
            for note in notes:
                if str(note.get("RelatedProspectId", "")).lower() == pid.lower():
                    event = evidence(dict(note, EventName="Note"))
                    if event and event["note"] and event not in result["events"]:
                        result["events"].append(event)
            result["notesRead"] = len(notes) < 50
        except (requests.RequestException, ValueError, TypeError, KeyError, AttributeError):
            result["notesRead"] = False
    result["events"].sort(key=lambda e: e["at"] or "", reverse=True)
    return result


def _review_contact(credentials, pid, reason):
    result = history(credentials, pid, include_contact=True)
    if not result.get("contact") or not result["complete"]:
        return dict(id=pid, error="Could not verify LSQ contact")
    feedback = [e for e in result["events"] if e["kind"] == "Feedback"]
    latest = feedback[0] if feedback else {}
    junk = any(re.match(r"^junk\b", value or "", re.I) for value in (
        result.get("stage"), result.get("callStatus"), latest.get("outcome"), latest.get("status")))
    if not junk or latest.get("reason", "") != reason:
        return dict(id=pid, error="Disposition changed. Refresh the report.")
    return dict(id=pid, **result["contact"])


def audit(db, account, ids, *, contact_reason=None):
    rows = db.query(LeadSquaredLead).filter(
        LeadSquaredLead.account_id == account.id, LeadSquaredLead.prospect_id.in_(ids),
        LeadSquaredLead.created_on >= intelligence_inception(account.id)).all()
    allowed = {r.prospect_id for r in rows if paid(r, account.id)}
    credentials = _get_lsq_credentials(account)
    with ThreadPoolExecutor(max_workers=3) as pool:
        if contact_reason is not None:
            return list(pool.map(lambda pid: _review_contact(credentials, pid, contact_reason), sorted(allowed)))
        if account.id == 2:
            from backend.services.dsi_data import APPLICATION_SUBMITTED_STATUSES
            return list(pool.map(lambda pid: history(credentials, pid, submitted_statuses=APPLICATION_SUBMITTED_STATUSES), sorted(allowed)))
        return list(pool.map(lambda pid: history(credentials, pid), sorted(allowed)))
