"""
Live data fetcher for DSU course performance report.
Pulls campaign spend from Google Ads API and leads from LeadSquared.
Maps both to the DSU course taxonomy.
"""
import json
import logging
import os
from datetime import date, datetime, timedelta, timezone
from collections import defaultdict
from typing import Dict, Any, List, Optional

from backend.services.crypto import decrypt
from backend.db.database import get_raw_connection
from backend.services.dsu_meta import fetch as _fetch_dsu_meta

logger = logging.getLogger("AdOptima")

DSU_SEASON_START = "2026-12-02"
DSU_SEASON_CAMPAIGNS = {24524607080: "B.Com"}
DSU_GOOGLE_CUSTOMER_ID = "2909919094"


class DsuSeasonSpendUnavailable(Exception):
    """Google Ads could not provide spend for the current season."""


def _dsu_report_today() -> date:
    return datetime.now(timezone(timedelta(hours=5, minutes=30))).date()


def dsu_season_spend_end() -> str:
    return (_dsu_report_today() - timedelta(days=1)).isoformat()


def _db_connect():
    """Return a DB-API connection. Works for SQLite and PostgreSQL."""
    return get_raw_connection()

# Cache for LSQ lead counts (keyed by "start_date_end_date")
_LSQ_CACHE: Dict[str, Dict[str, int]] = {}
_LSQ_CACHE_TIME: Dict[str, float] = {}
_LSQ_CACHE_TTL = 1800  # 30 minutes in seconds

# Course list as shown in DSU Table 1
DSU_COURSES = [
    "B.Tech", "MBA", "B.Sc Cyber Security", "School of Law", "BCA", "BBA",
    "B.Sc Biological Sciences", "M.Sc Data Science", "M.Sc Biological Sciences",
    "B.Sc Data Science", "M.Sc Cyber Security", "MCA", "B.Design", "JMC",
    "B.Pharm", "B.Com", "B.Sc Nursing", "BPT", "M.Tech", "DSAT",
]

# Keyword -> course mapping (order matters: more specific first)
CAMPAIGN_KEYWORDS = [
    ("msc_cybersecurity", "M.Sc Cyber Security"),
    ("msc_cyber", "M.Sc Cyber Security"),
    ("bsc_cybersecurity", "B.Sc Cyber Security"),
    ("bsc_cyber", "B.Sc Cyber Security"),
    ("cyber_security_display", "B.Sc Cyber Security"),
    ("cybersecurity", "B.Sc Cyber Security"),
    ("cyber security", "B.Sc Cyber Security"),
    ("biological_science_bsc", "B.Sc Biological Sciences"),
    ("bsc_biological", "B.Sc Biological Sciences"),
    ("biological_science_msc", "M.Sc Biological Sciences"),
    ("msc_biological", "M.Sc Biological Sciences"),
    ("biological science", "B.Sc Biological Sciences"),
    ("data_science_msc", "M.Sc Data Science"),
    ("msc_data", "M.Sc Data Science"),
    ("data_science_bsc", "B.Sc Data Science"),
    ("bsc_data", "B.Sc Data Science"),
    ("b.sc_data", "B.Sc Data Science"),
    ("data_science_display", "B.Sc Data Science"),
    ("data science s", "B.Sc Data Science"),
    ("b tech", "B.Tech"),
    ("btech", "B.Tech"),
    ("b_tech", "B.Tech"),
    ("b-tech", "B.Tech"),
    ("pmax_btech", "B.Tech"),
    ("iit jee", "B.Tech"),
    ("law", "School of Law"),
    ("llb", "School of Law"),
    ("mba", "MBA"),
    ("bca", "BCA"),
    ("bba", "BBA"),
    ("bcom", "B.Com"),
    ("b.com", "B.Com"),
    ("mca", "MCA"),
    ("b design", "B.Design"),
    ("bdesign", "B.Design"),
    ("b.design", "B.Design"),
    ("jmc", "JMC"),
    ("cjmc", "JMC"),
    ("b pharm", "B.Pharm"),
    ("bpharm", "B.Pharm"),
    ("pharm", "B.Pharm"),
    ("nursing", "B.Sc Nursing"),
    ("bpt", "BPT"),
    ("m.tech", "M.Tech"),
    ("mtech", "M.Tech"),
    ("dsat", "DSAT"),
]

# Student Source -> course mapping for LeadSquared
SOURCE_TO_COURSE = {
    "GGL-BTech": "B.Tech",
    "GGL-B.tech": "B.Tech",
    "GGL-DSAT": "B.Tech",
    "GGL-MBA": "MBA",
    "GGL-BCA": "BCA",
    "GGL-Law": "School of Law",
    "GGL_BBA": "BBA",
    "GGL_Biological_Science_BSc": "B.Sc Biological Sciences",
    "GGL_Biological_Science_MSc": "M.Sc Biological Sciences",
    "GGL_Cyber_Security_BSc": "B.Sc Cyber Security",
    "GGL_Cyber_Security_MSc": "M.Sc Cyber Security",
    "GGL_Data_Science_MSc": "M.Sc Data Science",
    "GGL_Data_Science_BSc": "B.Sc Data Science",
    "GGL-B.Pharm": "B.Pharm",
    "GGL-B.Design": "B.Design",
    "GGL-JMC": "JMC",
    "GGL-MCA": "MCA",
    "GGL_B.Com": "B.Com",
    "GGL-MSC.Biological.Science": "M.Sc Biological Sciences",
}

# Sources that should be excluded from lead counts entirely
EXCLUDED_SOURCES = {"DSPS-GGL"}


def _map_campaign_to_course(name: str) -> Optional[str]:
    """Map a Google Ads campaign name to a DSU course.

    Uses normalized substring matching (dots/underscores/hyphens stripped)
    following the AI_The_MIS logic so 'B.tech Ads' matches keyword 'b tech'.
    """
    low = name.lower()
    for kw, course in CAMPAIGN_KEYWORDS:
        if kw in low:
            return course
    # Normalized fallback: strip dots, underscores, hyphens
    norm = low.replace(".", "").replace("_", "").replace("-", "")
    for kw, course in CAMPAIGN_KEYWORDS:
        if kw.replace(".", "").replace("_", "").replace("-", "") in norm:
            return course
    return None


def _get_dsu_account_creds() -> Dict[str, Any]:
    """Load DSU's Google Ads credentials from the DB."""
    c = _db_connect()
    cur = c.cursor()
    cur.execute("SELECT google_credentials, google_login_customer_id FROM accounts WHERE name='DSU'")
    row = cur.fetchone()
    c.close()
    if not row or not row[0]:
        raise ValueError("DSU has no stored google_credentials")
    creds = json.loads(decrypt(row[0]))
    login_cid = (
        creds.get("login_customer_id")
        or (row[1] if len(row) > 1 and row[1] else None)
        or os.environ.get("GOOGLE_LOGIN_CUSTOMER_ID")
        or os.environ.get("GOOGLE_MCC_ID")
    )
    if login_cid:
        creds["login_customer_id"] = str(login_cid).replace("-", "").strip()
    return creds


def _get_dsu_google_ads_service():
    from google.ads.googleads.client import GoogleAdsClient

    creds = _get_dsu_account_creds()
    client_dict = {
        "developer_token": creds["developer_token"],
        "client_id": creds["client_id"],
        "client_secret": creds["client_secret"],
        "refresh_token": creds["refresh_token"],
        "use_proto_plus": True,
    }
    if creds.get("login_customer_id"):
        client_dict["login_customer_id"] = creds["login_customer_id"]
    return GoogleAdsClient.load_from_dict(client_dict).get_service("GoogleAdsService")


def _dsu_google_campaign_course(campaign) -> Optional[str]:
    course = DSU_SEASON_CAMPAIGNS.get(campaign.id) or _map_campaign_to_course(campaign.name)
    return "B.Tech" if course == "DSAT" else course


def _fetch_google_ads_campaign_status() -> Optional[Dict[str, str]]:
    """Get course status from the DSU account, independently of reported spend."""
    try:
        service = _get_dsu_google_ads_service()
        query = "SELECT campaign.id, campaign.name, campaign.status FROM campaign"
        status_by_course = {}
        for row in service.search(customer_id=DSU_GOOGLE_CUSTOMER_ID, query=query):
            course = _dsu_google_campaign_course(row.campaign)
            if not course:
                continue
            status = str(row.campaign.status).upper()
            if status in ("ENABLED", "CAMPAIGNSTATUS.ENABLED", "2"):
                status_by_course[course] = "Live"
            elif status in ("PAUSED", "CAMPAIGNSTATUS.PAUSED", "3"):
                status_by_course.setdefault(course, "Paused")
        return status_by_course
    except Exception:
        logger.exception("DSU campaign status fetch failed")
        return None


def _fetch_google_ads_spend(start_date: str, end_date: str, live_only: bool = False) -> Dict[str, float]:
    """Fetch campaign-level spend from Google Ads, mapped to courses.
    GST (18%) is applied per-day on spend from 19-Jun-2026 onwards.
    
    Args:
        live_only: if True, only include enabled/live/active campaigns (Table 1).
                   if False, include all campaigns regardless of status (Table 2).
    
    Returns {course: spend_float}."""
    try:
        service = _get_dsu_google_ads_service()
        query = f"""
            SELECT
              campaign.id,
              campaign.name,
              campaign.status,
              segments.date,
              metrics.cost_micros
            FROM campaign
            WHERE segments.date BETWEEN '{start_date}' AND '{end_date}'
        """
        response = service.search(customer_id=DSU_GOOGLE_CUSTOMER_ID, query=query)
        course_spend = defaultdict(float)
        for row in response:
            cost = (row.metrics.cost_micros or 0) / 1_000_000.0
            if cost == 0:
                continue
            if live_only:
                status_str = str(row.campaign.status).lower() if row.campaign.status else ""
                if status_str not in ("enabled", "live", "active", "campaignstatus.enabled", "2"):
                    continue
            spend_date = str(row.segments.date)
            if spend_date >= DSU_GST_TRANSITION_DATE:
                cost = cost * GST_MULTIPLIER
            course = _map_campaign_to_course(row.campaign.name)
            if course:
                course_spend[course] += cost
        return dict(course_spend)
    except Exception as e:
        logger.error(f"DSU Google Ads spend fetch FAILED for {start_date}..{end_date}: {type(e).__name__}: {e}")
        raise


def _fetch_google_ads_spend_safe(start_date: str, end_date: str, live_only: bool = False) -> Dict[str, float]:
    """Wrapper that captures the error message so the UI can surface it."""
    from backend.db.database import get_active_db
    try:
        return _fetch_google_ads_spend(start_date, end_date, live_only=live_only)
    except Exception as e:
        _spend_error_holder["message"] = f"{type(e).__name__}: {e}"
        _spend_error_holder["db"] = get_active_db()
        return {}


# Module-level holder so routes can read the last spend-fetch error
_spend_error_holder: Dict[str, Any] = {"message": None, "db": None}


def _fetch_lsq_leads(start_date: str, end_date: str, account_id: int = None) -> Dict[str, int]:
    """Fetch leads from the local LeadSquared mirror.

    The local mirror is kept up-to-date by the scheduler. This makes InsightDesk
    reports load in milliseconds instead of waiting for the slow LSQ API.
    Falls back to direct API only if the mirror is empty or account_id is missing.
    """
    if account_id is None:
        return {}

    from backend.db.database import SessionLocal
    from backend.db.models import LeadSquaredLead
    from backend.services.lsq_mirror import count_leads_by_course, sync_account_leads

    db = SessionLocal()
    try:
        # Trigger a lightweight incremental sync if mirror is empty
        existing = db.query(LeadSquaredLead).filter(LeadSquaredLead.account_id == account_id).first()
        if not existing:
            logger.warning(f"LSQ mirror empty for account {account_id}, falling back to direct API")
            return _fetch_lsq_leads_direct(start_date, end_date, account_id)

        # Auto-sync if the requested range includes recent dates and the mirror
        # has not been synced in the last few hours. This prevents users from
        # seeing stale "yesterday" lead counts before the scheduled sync runs.
        _ensure_mirror_fresh(db, account_id, end_date)

        # Use the local mirror for fast filtering by CreatedOn date
        counts = count_leads_by_course(db, account_id, start_date, end_date)
        logger.info(f"LSQ mirror query for account {account_id} {start_date}-{end_date}: {counts}")
        return counts
    except Exception as e:
        logger.exception(f"LSQ mirror query failed for account {account_id}: {e}")
        return _fetch_lsq_leads_direct(start_date, end_date, account_id)
    finally:
        db.close()


def _ensure_mirror_fresh(db, account_id: int, end_date: str) -> None:
    """Trigger an incremental sync if the mirror may be stale for the report date.

    A mirror is considered stale for a report when:
      - the report end date is today or yesterday, AND
      - the latest synced_at in the mirror is more than 90 minutes old.

    This is a no-op if the mirror is already fresh, so report loading stays fast.
    """
    from datetime import datetime, timedelta, date
    from backend.db.models import LeadSquaredLead
    from backend.services.lsq_mirror import sync_account_leads

    try:
        report_end = date.fromisoformat(end_date)
    except Exception:
        return

    today = date.today()
    if report_end not in (today, today - timedelta(days=1), today - timedelta(days=2)):
        return

    latest = (
        db.query(LeadSquaredLead)
        .filter(LeadSquaredLead.account_id == account_id)
        .order_by(LeadSquaredLead.synced_at.desc())
        .first()
    )
    if not latest or not latest.synced_at:
        return

    age_minutes = (datetime.utcnow() - latest.synced_at).total_seconds() / 60.0
    if age_minutes <= 90:
        return

    # Run the pre-report sync in a BACKGROUND thread so the report request is
    # never blocked. An inline sync here took minutes on Railway (source-field
    # scans against the slow LSQ API) and blew past the gateway timeout -> 502.
    logger.info(
        f"LSQ mirror for account {account_id} is {age_minutes:.0f} minutes old; "
        f"triggering background sync (report served from current mirror data)"
    )
    import threading

    def _bg_sync():
        from backend.db.database import SessionLocal as _SL
        bg_db = _SL()
        try:
            sync_account_leads(account_id, db=bg_db)
            logger.info(f"Background LSQ sync for account {account_id} completed")
        except Exception as e:
            logger.warning(f"Background LSQ sync failed for account {account_id}: {e}")
        finally:
            bg_db.close()

    threading.Thread(target=_bg_sync, daemon=True).start()


def _fetch_lsq_leads_direct(start_date: str, end_date: str, account_id: int = None) -> Dict[str, int]:
    """Direct API fallback. Kept for cold-start / mirror rebuild scenarios."""
    cache_key = f"{account_id}_{start_date}_{end_date}"
    import time
    if cache_key in _LSQ_CACHE and (time.time() - _LSQ_CACHE_TIME.get(cache_key, 0)) < _LSQ_CACHE_TTL:
        logger.info(f"LSQ leads cache hit for {cache_key}")
        return _LSQ_CACHE[cache_key]

    from backend.services.lsq_mirror import _parse_lsq_date, shared_paid_campaign_course, shared_paid_source
    import requests
    import sqlite3
    from datetime import date, timedelta
    from backend.services.config import load_config

    access_key = ""
    secret_key = ""
    base_url = ""

    if account_id:
        from backend.db.database import SessionLocal
        from backend.db.models import Account

        s = SessionLocal()
        try:
            acc = s.query(Account).filter(Account.id == account_id).first()
            if acc and acc.lsq_access_key and acc.lsq_secret_key:
                access_key = acc.lsq_access_key
                secret_key = acc.lsq_secret_key
                base_url = acc.lsq_base_url or ""
                logger.info(f"Using per-account LSQ creds for account_id={account_id}")
        finally:
            s.close()

    if not access_key:
        cfg = load_config()
        access_key = cfg.get("leadsquared_access_key", "")
        secret_key = cfg.get("leadsquared_secret_key", "")
        base_url = cfg.get("leadsquared_base_url", "")
        logger.info(f"Using global LSQ creds for account_id={account_id}")

    if not base_url or not access_key or not secret_key:
        logger.warning(f"LeadSquared credentials not configured for account_id={account_id}; leads will be 0.")
        return {}
    base_url = base_url.rstrip("/")
    if not base_url.endswith("/v2"):
        base_url = base_url + "/v2"

    today_str = (date.today() + timedelta(days=1)).isoformat()
    search_from = start_date
    search_to = today_str

    url = f"{base_url}/LeadManagement.svc/Leads.RecentlyModified"
    course_leads = defaultdict(int)
    page = 1
    # Bounded to prevent gateway 502s on Railway when the mirror is empty
    max_pages = 20
    total_records = None
    total_fetched = 0

    while page <= max_pages:
        payload = {
            "Parameter": {
                "FromDate": f"{search_from} 00:00:00",
                "ToDate": f"{search_to} 23:59:59",
            },
            "Columns": {
                "Include_CSV": "ProspectID,Source,SourceCampaign,CreatedOn,mx_Student_Source,mx_Student_Stage,mx_Application_Status,mx_Latest_Source,mx_Secondary_Source"
            },
            "Paging": {"PageIndex": page, "PageSize": 1000},
            "Sorting": {"ColumnName": "ProspectAutoId", "Direction": "1"},
        }
        success = False
        for attempt in range(3):
            try:
                r = requests.post(url, params={"accessKey": access_key, "secretKey": secret_key}, json=payload, timeout=120)
                r.raise_for_status()
                resp = r.json()
                success = True
                break
            except Exception as e:
                logger.warning(f"LeadSquared page {page} attempt {attempt+1} failed: {e}")
                time.sleep(5)
        if not success:
            logger.error(f"LeadSquared page {page} failed after 3 retries, stopping")
            break

        if total_records is None:
            total_records = resp.get("RecordCount", 0)
            logger.info(f"LSQ total modified leads {search_from} to {search_to}: {total_records}")
        records = resp.get("Leads", [])
        if not records:
            break

        for rec in records:
            props = {}
            for item in rec.get("LeadPropertyList", []):
                props[item.get("Attribute", "")] = item.get("Value", "")
            created = (props.get("CreatedOn") or "")
            source = (props.get("Source") or "")

            student_source = (props.get("mx_Student_Source") or "")
            tag = shared_paid_source(source, student_source)
            created_day = _parse_lsq_date(created) if tag else created[:10]
            if not (start_date <= created_day <= end_date) or tag == "CHL-META":
                continue

            source_campaign = props.get("SourceCampaign")
            if tag:
                course = shared_paid_campaign_course(source_campaign, is_dsi=False)
                if course is None:
                    continue
            else:
                course = None

            latest_source = (props.get("mx_Latest_Source") or "")
            secondary_source = (props.get("mx_Secondary_Source") or "")
            source_combined = " ".join([source, student_source, latest_source, secondary_source]).upper()
            if not tag and "GGL" not in source_combined and "PROGRAMMATIC" not in source_combined:
                continue

            course = course or SOURCE_TO_COURSE.get(source)
            if not course:
                course = _map_campaign_to_course(source)
            if course:
                course_leads[course] += 1
            else:
                course_leads[source] += 1

        total_fetched += len(records)
        logger.info(f"LSQ page {page}: fetched {len(records)} (total: {total_fetched}/{total_records}), ggl/prog leads: {sum(course_leads.values())}")
        if len(records) < 1000:
            break
        page += 1

    result = dict(course_leads)
    _LSQ_CACHE[cache_key] = result
    _LSQ_CACHE_TIME[cache_key] = time.time()
    logger.info(f"LSQ leads cached for {cache_key}: {sum(result.values())} total GGL/Programmatic leads across {len(result)} courses")
    return result


def fetch_dsu_daily(report_date: str) -> List[Dict[str, Any]]:
    """Fetch daily course performance for a given date.
    Returns list of {course, leads, cpl, spend} sorted by spend desc.
    Only courses with spend > 0 or leads > 0 are included."""
    spend_data = _fetch_google_ads_spend_safe(report_date, report_date)
    lead_data = _fetch_lsq_leads(report_date, report_date, account_id=1)

    rows = []
    for course in DSU_COURSES:
        spend = round(spend_data.get(course, 0))
        leads = lead_data.get(course, 0)
        if spend <= 0 and leads <= 0:
            continue
        cpl = round(spend / leads) if leads else None
        rows.append({"course": course, "leads": leads, "cpl": cpl, "spend": spend})

    rows.sort(key=lambda r: -r["spend"])
    return rows


def fetch_dsu_cumulative(start_date: str, end_date: str) -> List[Dict[str, Any]]:
    """Fetch cumulative course performance from start_date to end_date.
    Returns list of {course, leads, cpl, spend} sorted by spend desc.
    Only courses with spend > 0 or leads > 0 are included."""
    spend_data = _fetch_google_ads_spend_safe(start_date, end_date)
    lead_data = _fetch_lsq_leads(start_date, end_date, account_id=1)

    rows = []
    all_courses = set(DSU_COURSES) | set(spend_data.keys()) | set(lead_data.keys())
    for course in all_courses:
        spend = round(spend_data.get(course, 0))
        leads = lead_data.get(course, 0)
        if spend <= 0 and leads <= 0:
            continue
        cpl = round(spend / leads) if leads else None
        rows.append({"course": course, "leads": leads, "cpl": cpl, "spend": spend})

    rows.sort(key=lambda r: -r["spend"])
    return rows


def fetch_dsu_daily_range(start_date: str, end_date: str) -> List[Dict[str, Any]]:
    """Fetch course performance for a date range (Table 1).
    All campaigns (enabled, paused, or otherwise) are included in spend.
    Returns list of {course, leads, cpl, spend} sorted by spend desc.
    Only courses with leads > 0 or spend > 0 are included."""
    if end_date >= DSU_SEASON_START:
        return _fetch_dsu_season_performance(start_date, end_date)

    spend_data = _fetch_google_ads_spend_safe(start_date, end_date, live_only=False)
    lead_data = _fetch_lsq_leads(start_date, end_date, account_id=1)

    rows = []
    for course in DSU_COURSES:
        spend = round(spend_data.get(course, 0))
        leads = lead_data.get(course, 0)
        if spend <= 0 and leads <= 0:
            continue
        cpl = round(spend / leads) if leads else None
        rows.append({"course": course, "leads": leads, "cpl": cpl, "spend": spend})

    rows.sort(key=lambda r: -r["spend"])
    return rows


# ============================================================================
# Table 3: Lead Attribution Pivot (Student Source × Student Stage)
# ============================================================================

def _fetch_lsq_lead_details(start_date: str, end_date: str, account_id: int = 1, *, include_meta=False) -> List[Dict[str, Any]]:
    """Fetch full lead details from the local LeadSquared mirror.

    Tables 3, 4, 6 need stage and application_status. The mirror stores these,
    so we query locally instead of hitting the slow LSQ API each time.
    """
    from backend.db.database import SessionLocal
    from backend.db.models import LeadSquaredLead
    from backend.services.lsq_mirror import get_lead_details

    db = SessionLocal()
    try:
        existing = db.query(LeadSquaredLead).filter(LeadSquaredLead.account_id == account_id).first()
        if not existing:
            logger.warning(f"LSQ mirror empty for account {account_id}, falling back to direct API for lead details")
            return _fetch_lsq_lead_details_direct(start_date, end_date, account_id, include_meta=include_meta)

        _ensure_mirror_fresh(db, account_id, end_date)

        leads = get_lead_details(db, account_id, start_date, end_date, include_meta=include_meta)
        logger.info(f"LSQ mirror detail query for account {account_id} {start_date}-{end_date}: {len(leads)} leads")
        return leads
    except Exception as e:
        logger.exception(f"LSQ mirror detail query failed for account {account_id}: {e}")
        return _fetch_lsq_lead_details_direct(start_date, end_date, account_id, include_meta=include_meta)
    finally:
        db.close()


def _fetch_lsq_lead_details_direct(start_date: str, end_date: str, account_id: int = 1, *, include_meta=False) -> List[Dict[str, Any]]:
    """Direct API fallback for lead details (cold-start / mirror rebuild)."""
    from backend.services.lsq_mirror import _parse_lsq_date, shared_paid_campaign_course, shared_paid_source
    import requests
    import sqlite3
    import time as time_module
    from datetime import date, timedelta
    from backend.services.config import load_config

    access_key = ""
    secret_key = ""
    base_url = ""

    if account_id:
        from backend.db.database import SessionLocal
        from backend.db.models import Account

        s = SessionLocal()
        try:
            acc = s.query(Account).filter(Account.id == account_id).first()
            if acc and acc.lsq_access_key and acc.lsq_secret_key:
                access_key = acc.lsq_access_key
                secret_key = acc.lsq_secret_key
                base_url = acc.lsq_base_url or ""
        finally:
            s.close()

    if not access_key:
        cfg = load_config()
        access_key = cfg.get("leadsquared_access_key", "")
        secret_key = cfg.get("leadsquared_secret_key", "")
        base_url = cfg.get("leadsquared_base_url", "")

    if not base_url or not access_key or not secret_key:
        logger.warning(f"LeadSquared credentials not configured for account_id={account_id}; returning empty list.")
        return []

    base_url = base_url.rstrip("/")
    if not base_url.endswith("/v2"):
        base_url = base_url + "/v2"

    # Bounded window: clamp to the last 45 days. Requesting 8+ months of
    # RecentlyModified data inline blew past gateway timeouts on Railway.
    try:
        if date.fromisoformat(start_date) < date.today() - timedelta(days=45):
            logger.warning(
                f"LSQ lead-details fallback: clamping start {start_date} to "
                f"{(date.today() - timedelta(days=45)).isoformat()} (45-day bound). "
                f"Older data appears once the mirror sync completes."
            )
            start_date = (date.today() - timedelta(days=45)).isoformat()
    except Exception:
        pass

    today_str = (date.today() + timedelta(days=1)).isoformat()
    search_from = start_date
    search_to = today_str

    url = f"{base_url}/LeadManagement.svc/Leads.RecentlyModified"
    all_leads = []
    page = 1
    # Bounded: 20 pages x 1000 records. Unbounded paging blocked requests long
    # enough to trigger gateway 502s on Railway when the mirror was empty.
    max_pages = 20
    total_records = None
    total_fetched = 0

    while page <= max_pages:
        payload = {
            "Parameter": {
                "FromDate": f"{search_from} 00:00:00",
                "ToDate": f"{search_to} 23:59:59",
            },
            "Columns": {
                "Include_CSV": "ProspectID,Source,SourceCampaign,CreatedOn,mx_Student_Source,mx_Student_Stage,mx_Application_Status,mx_Latest_Source,mx_Secondary_Source"
            },
            "Paging": {"PageIndex": page, "PageSize": 1000},
            "Sorting": {"ColumnName": "ProspectAutoId", "Direction": "1"},
        }
        success = False
        for attempt in range(3):
            try:
                r = requests.post(url, params={"accessKey": access_key, "secretKey": secret_key}, json=payload, timeout=120)
                r.raise_for_status()
                resp = r.json()
                success = True
                break
            except Exception as e:
                logger.warning(f"LeadSquared detail page {page} attempt {attempt+1} failed: {e}")
                time_module.sleep(5)
        if not success:
            logger.error(f"LeadSquared detail page {page} failed after 3 retries, stopping")
            break

        if total_records is None:
            total_records = resp.get("RecordCount", 0)
            logger.info(f"LSQ detail total modified leads {search_from} to {search_to}: {total_records}")
        records = resp.get("Leads", [])
        if not records:
            break

        for rec in records:
            props = {}
            for item in rec.get("LeadPropertyList", []):
                props[item.get("Attribute", "")] = item.get("Value", "")
            created = (props.get("CreatedOn") or "")
            source = (props.get("Source") or "")
            student_source = (props.get("mx_Student_Source") or "")
            tag = shared_paid_source(source, student_source)
            created_day = _parse_lsq_date(created) if tag else created[:10]
            if not (start_date <= created_day <= end_date) or (tag == "CHL-META" and not include_meta):
                continue

            source_campaign = props.get("SourceCampaign")
            if tag:
                course = shared_paid_campaign_course(source_campaign, is_dsi=False)
                if course is None:
                    continue
            else:
                course = None

            latest_source = (props.get("mx_Latest_Source") or "")
            secondary_source = (props.get("mx_Secondary_Source") or "")
            source_combined = " ".join([source, student_source, latest_source, secondary_source]).upper()
            if not tag and "GGL" not in source_combined and "PROGRAMMATIC" not in source_combined:
                continue

            stage = (props.get("mx_Student_Stage") or "")
            application_status = (props.get("mx_Application_Status") or "")
            course = course or SOURCE_TO_COURSE.get(source)
            if not course:
                course = _map_campaign_to_course(source)

            all_leads.append({
                "source": source,
                "student_source": student_source,
                "stage": stage,
                "application_status": application_status,
                "created_on": created_day,
                "course": course or source,
            })

        total_fetched += len(records)
        logger.info(f"LSQ detail page {page}: fetched {len(records)} (total: {total_fetched}/{total_records}), filtered leads: {len(all_leads)}")
        if len(records) < 1000:
            break
        page += 1

    logger.info(f"LSQ detail fetch complete: {len(all_leads)} GGL/Programmatic leads for {start_date} to {end_date}")
    return all_leads


def fetch_dsu_lead_pivot(start_date: str, end_date: str) -> Dict[str, Any]:
    """Fetch lead attribution pivot: Student Source × Student Stage (Table 3).
    Returns {stages: [...], rows: [{source, stage1: count, ...}], column_totals: {...}, grand_total: int}"""
    leads = _fetch_lsq_lead_details(start_date, end_date, account_id=1)

    matrix_map = defaultdict(lambda: defaultdict(int))
    unique_stages = set()

    for lead in leads:
        source = lead["source"]
        stage = lead["stage"]
        if source and stage:
            matrix_map[source][stage] += 1
            unique_stages.add(stage)

    all_stages = sorted(unique_stages)

    rows = []
    for source in sorted(matrix_map.keys()):
        row = {"source": source}
        for stage in all_stages:
            row[stage] = matrix_map[source].get(stage, 0)
        rows.append(row)

    column_totals = {}
    grand_total = 0
    for stage in all_stages:
        col_sum = sum(matrix_map[source].get(stage, 0) for source in matrix_map)
        column_totals[stage] = col_sum
        grand_total += col_sum

    return {
        "stages": all_stages,
        "rows": rows,
        "column_totals": column_totals,
        "grand_total": grand_total,
    }


# ============================================================================
# Table 4: Application Submitted and CPA by Campus/Program
# ============================================================================

APPLICATION_SUBMITTED_STATUSES = {
    "application fee paid",
    "application submitted",
    "enrolled",
    "partially paid",
}

# Campus mapping: Campus 4 = B.Tech; Campus 3 = all others
# 2027–28 planning targets for submitted applications. Use DSU's prior-season
# application counts as the baseline and AISHE 2023–24 enrolment as a demand
# check. Keep trial goals for courses with limited prior submissions.
CAMPUS4_COURSES = [
    {"key": "B.Tech", "display": "B.Tech", "target": 325},
]
CAMPUS3_COURSES = [
    {"key": "B.Sc Data Science", "display": "BSc Data Science", "target": 5},
    {"key": "M.Sc Data Science", "display": "MSc Data Science", "target": 6},
    {"key": "School of Law", "display": "LAW", "target": 18},
    {"key": "MBA", "display": "MBA", "target": 30},
    {"key": "BBA", "display": "BBA", "target": 15},
    {"key": "BCA", "display": "BCA", "target": 25},
    {"key": "JMC", "display": "JMC", "target": 5},
    {"key": "B.Sc Biological Sciences", "display": "B.Sc. Biological Science", "target": 25},
    {"key": "M.Sc Biological Sciences", "display": "M.Sc. Biological Science", "target": 12},
    {"key": "B.Sc Cyber Security", "display": "B.Sc. Cyber security", "target": 6},
    {"key": "M.Sc Cyber Security", "display": "M.Sc. Cyber security", "target": 7},
    {"key": "B.Com", "display": "B Com", "target": 15},
    {"key": "B.Design", "display": "B Design", "target": 6},
    {"key": "MCA", "display": "MCA", "target": 10},
]


def fetch_dsu_application_mis(start_date: str, end_date: str) -> Dict[str, Any]:
    """Report LeadSquared submissions and Google Ads spend by campus and program."""
    if end_date >= DSU_SEASON_START:
        start_date = max(start_date, DSU_SEASON_START)
    leads = _fetch_lsq_lead_details(start_date, end_date, account_id=1, include_meta=True)

    from backend.services.lsq_mirror import shared_paid_source

    submitted_counts = defaultdict(int)
    meta_submitted_counts = defaultdict(int)
    for lead in leads:
        status_lower = (lead["application_status"] or "").lower().strip()
        sources = [(lead.get(field) or "").strip().upper() for field in ("source", "student_source")]
        tag = shared_paid_source(*sources)
        google_attributed = tag == "CHL-GGL" if tag else any(
            source.startswith(("GGL-", "GGL_")) or source in {"GGL", "GOOGLE", "GOOGLE ADS"}
            for source in sources
        )
        if status_lower not in APPLICATION_SUBMITTED_STATUSES or EXCLUDED_SOURCES.intersection(sources):
            continue
        course = lead["course"]
        if course in ("Direct Traffic", "GGL-DSAT"):
            course = "B.Tech"
        if tag == "CHL-META":
            meta_submitted_counts[course] += 1
        elif google_attributed:
            submitted_counts[course] += 1

    if end_date >= DSU_SEASON_START:
        spend_data = _fetch_dsu_season_spend_by_course(start_date, end_date)
    else:
        cumulative_rows = fetch_dsu_cumulative_range(start_date, end_date)
        spend_data = {row["course"]: row["spend"] for row in cumulative_rows}

    meta_spend, _, meta_error = _dsu_meta_by_course(start_date, end_date)

    def build_rows(course_list):
        rows = []
        for c in course_list:
            google_submitted = submitted_counts.get(c["key"], 0)
            meta_submitted = meta_submitted_counts.get(c["key"], 0)
            submitted = google_submitted + meta_submitted
            google_amount = spend_data.get(c["key"], 0)
            meta_amount = meta_spend.get(c["key"], 0)
            spend = google_amount + meta_amount
            cpa = round(spend / submitted) if submitted > 0 else 0
            rows.append({
                "course": c["display"],
                "submitted": submitted,
                "google_submitted": google_submitted,
                "meta_submitted": meta_submitted,
                "google_spend": google_amount,
                "meta_spend": None if meta_error else meta_amount,
                "spend": spend,
                "cpa": cpa,
                "target": c["target"],
            })
        return rows

    def build_total(rows):
        total_submitted = sum(r["submitted"] for r in rows)
        total_spend = sum(r["spend"] for r in rows)
        total_cpa = round(total_spend / total_submitted) if total_submitted > 0 else 0
        total_target = sum(r["target"] for r in rows)
        return {
            "course": "Total",
            "submitted": total_submitted,
            "google_submitted": sum(r["google_submitted"] for r in rows),
            "meta_submitted": sum(r["meta_submitted"] for r in rows),
            "google_spend": round(sum(r["google_spend"] for r in rows)),
            "meta_spend": None if meta_error else round(sum(r["meta_spend"] for r in rows)),
            "spend": round(total_spend),
            "cpa": total_cpa,
            "target": total_target,
        }

    campus4_rows = build_rows(CAMPUS4_COURSES)
    campus3_rows = build_rows(CAMPUS3_COURSES)
    unassigned = _dsu_programs_without_campus({**submitted_counts, **meta_submitted_counts, **spend_data, **meta_spend})
    other_rows = build_rows(unassigned)
    campus4_total = build_total(campus4_rows)
    campus3_total = build_total(campus3_rows)

    grand_total = build_total(campus4_rows + campus3_rows + other_rows)
    grand_total["course"] = "GRAND TOTAL"
    for row in campus4_rows + campus3_rows + other_rows:
        row["spend"] = round(row["spend"])
        row["google_spend"] = round(row["google_spend"])
        if row["meta_spend"] is not None:
            row["meta_spend"] = round(row["meta_spend"])

    return {
        "spend_start": start_date,
        "spend_end": end_date,
        "meta_error": meta_error,
        "other_rows": other_rows,
        "campus4_rows": campus4_rows,
        "campus3_rows": campus3_rows,
        "campus4_total": campus4_total,
        "campus3_total": campus3_total,
        "grand_total": grand_total,
    }


# ============================================================================
# Table 5: Budget MIS by Campus and Program
# ============================================================================

def fetch_dsu_budget_mis(start_date: str, end_date: str, db_session=None) -> Dict[str, Any]:
    """Report current-season Google spend and receipts by campus and program."""
    spend_data = _fetch_dsu_season_spend_by_course(start_date, end_date)
    meta_spend, meta_status, meta_error = _dsu_meta_by_course(start_date, end_date)

    live_status_by_course = _fetch_google_ads_campaign_status()
    budget_by_campus = defaultdict(float)
    for entry in _dsu_season_budget_entries(db_session):
        budget_by_campus[_dsu_budget_campus(entry.campus)] += entry.amount
    campus4_budget = budget_by_campus["Campus 4"]
    campus3_budget = budget_by_campus["Campus 3"]

    campus4_courses = CAMPUS4_COURSES
    campus3_courses = CAMPUS3_COURSES

    def build_rows(course_list):
        rows = []
        for c in course_list:
            google_amount = spend_data.get(c["key"], 0)
            meta_amount = meta_spend.get(c["key"], 0)
            status = live_status_by_course.get(c["key"], "—") if live_status_by_course is not None else "Unknown"
            rows.append({
                "course": c["display"],
                "status": status,
                "meta_status": meta_status.get(c["key"], "—"),
                "google_spend": round(google_amount),
                "meta_spend": None if meta_error else round(meta_amount),
                "spend": round(google_amount + meta_amount),
            })
        return rows

    campus4_rows = build_rows(campus4_courses)
    campus3_rows = build_rows(campus3_courses)

    other_rows = build_rows(_dsu_programs_without_campus({**spend_data, **meta_spend, **meta_status}))

    def build_total(name, budget, keys):
        google_amount = sum(spend_data.get(key, 0) for key in keys)
        meta_amount = sum(meta_spend.get(key, 0) for key in keys)
        spend = google_amount + meta_amount
        return {
            "course": name, "budget": round(budget), "spend": round(spend),
            "google_spend": round(google_amount), "meta_spend": None if meta_error else round(meta_amount),
            "remaining": round(budget - spend),
        }

    return {
        "other_rows": other_rows,
        "spend_start": max(start_date, DSU_SEASON_START),
        "spend_end": end_date,
        "meta_error": meta_error,
        "campus4_rows": campus4_rows,
        "campus3_rows": campus3_rows,
        "campus4_total": build_total("Total", campus4_budget, [c["key"] for c in campus4_courses]),
        "campus3_total": build_total("Total", campus3_budget, [c["key"] for c in campus3_courses]),
        "grand_total": build_total("GRAND TOTAL", campus4_budget + campus3_budget, spend_data.keys() | meta_spend.keys()),
    }


# ============================================================================
# Table 6: Lead Stage Summary
# ============================================================================

def fetch_dsu_lead_stages(start_date: str, end_date: str) -> Dict[str, Any]:
    """Fetch Lead Stage Summary (Table 6).
    Returns {rows: [{stage, count, percentage}], total: int}"""
    leads = _fetch_lsq_lead_details(start_date, end_date, account_id=1)

    counts_map = defaultdict(int)
    total = 0

    for lead in leads:
        stage = lead["stage"]
        if stage:
            counts_map[stage] += 1
            total += 1

    rows = []
    for stage, count in counts_map.items():
        percentage = round((count / total) * 100) if total > 0 else 0
        rows.append({"stage": stage, "count": count, "percentage": percentage})

    rows.sort(key=lambda r: (-r["count"], r["stage"]))

    return {
        "rows": rows,
        "total": total,
    }



DSU_INCEPTION_DATE = "2025-11-28"
DSU_NEW_ACCOUNT_START = "2026-04-01"  # new Google Ads account goes live
DSU_GST_TRANSITION_DATE = "2026-06-19"
GST_MULTIPLIER = 1.18


def _fetch_dsu_season_daily_spend(start_date: str, end_date: str) -> List[tuple[str, str, float]]:
    """Fetch GST-inclusive daily spend for current-season DSU campaigns."""
    start_date = max(date.fromisoformat(start_date).isoformat(), DSU_SEASON_START)
    end_date = date.fromisoformat(end_date).isoformat()
    if end_date < start_date:
        return []

    query = f"""
        SELECT campaign.id, campaign.name, segments.date, metrics.cost_micros
        FROM campaign
        WHERE segments.date BETWEEN '{start_date}' AND '{end_date}'
    """
    spend_rows = []
    try:
        service = _get_dsu_google_ads_service()
        for row in service.search(customer_id=DSU_GOOGLE_CUSTOMER_ID, query=query):
            day = str(row.segments.date)
            if start_date <= day <= end_date and row.metrics.cost_micros:
                course = _dsu_google_campaign_course(row.campaign) or "Unmapped campaigns"
                spend = row.metrics.cost_micros / 1_000_000
                if day >= DSU_GST_TRANSITION_DATE:
                    spend *= GST_MULTIPLIER
                spend_rows.append((day, course, spend))
    except Exception as exc:
        logger.exception("DSU season Google Ads spend could not be loaded")
        raise DsuSeasonSpendUnavailable("Unable to load DSU Google Ads spend. Try again shortly.") from exc
    return spend_rows


def _fetch_dsu_season_spend_by_course(start_date: str, end_date: str) -> Dict[str, float]:
    totals = defaultdict(float)
    for _, course, spend in _fetch_dsu_season_daily_spend(start_date, end_date):
        totals[course] += spend
    return dict(totals)


def _fetch_dsu_season_performance(start_date: str, end_date: str) -> List[Dict[str, Any]]:
    start_date = max(start_date, DSU_SEASON_START)
    spend = _fetch_dsu_season_spend_by_course(start_date, end_date)
    leads = _fetch_lsq_leads(start_date, end_date, account_id=1)
    meta_spend, _, meta_error = _dsu_meta_by_course(start_date, end_date)
    meta_leads = defaultdict(int)
    from backend.services.lsq_mirror import shared_paid_source
    for lead in _fetch_lsq_lead_details(start_date, end_date, include_meta=True):
        if shared_paid_source(lead.get("source"), lead.get("student_source")) == "CHL-META":
            meta_leads[lead["course"]] += 1
    rows = []
    for course in spend.keys() | leads.keys() | meta_spend.keys() | meta_leads.keys():
        google_amount = spend.get(course, 0)
        meta_amount = meta_spend.get(course, 0)
        amount = google_amount + meta_amount
        count = leads.get(course, 0) + meta_leads.get(course, 0)
        if amount or count:
            rows.append({
                "course": course, "leads": count, "spend": amount,
                "google_leads": leads.get(course, 0), "meta_leads": meta_leads.get(course, 0),
                "google_spend": google_amount, "meta_spend": None if meta_error else meta_amount,
                "meta_error": meta_error,
                "cpl": round(amount / count) if count else None,
            })
    return sorted(rows, key=lambda row: (-row["spend"], row["course"]))


def _dsu_meta_by_course(start_date, end_date):
    rows, statuses, error = _fetch_dsu_meta(max(start_date, DSU_SEASON_START), end_date)
    spend = defaultdict(float)
    for _, course, amount in rows:
        spend[course] += amount
    return spend, statuses, error


def _dsu_programs_without_campus(spend_data: Dict[str, float]) -> List[Dict[str, Any]]:
    campus_courses = {course["key"] for course in CAMPUS4_COURSES + CAMPUS3_COURSES}
    return [
        {"key": course, "display": course, "target": 0}
        for course in sorted(spend_data.keys() - campus_courses)
        if spend_data[course]
    ]


def _dsu_season_budget_entries(db_session):
    if db_session is None:
        return []
    from backend.db.models import DsuBudgetEntry

    return (
        db_session.query(DsuBudgetEntry)
        .filter(DsuBudgetEntry.entry_date >= DSU_SEASON_START)
        .order_by(DsuBudgetEntry.entry_date, DsuBudgetEntry.id)
        .all()
    )


def _dsu_budget_campus(campus: Optional[str]) -> str:
    campus = (campus or "").strip().lower()
    return "Campus 4" if "campus 4" in campus or campus == "4" else "Campus 3"


def _normalize_month_key(month_str: str) -> str:
    """Normalize various month formats to 'MMM-YYYY' e.g. 'Jun-2026'."""
    if not month_str:
        return ""
    from datetime import date as date_type
    months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
              "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

    s = month_str.strip()

    try:
        if "-" in s and len(s.split("-")) == 2:
            parts = s.split("-")
            month_name = parts[0]
            year = parts[1]
            if len(year) == 2:
                year = "20" + year
            for i, m in enumerate(months):
                if month_name.lower() == m.lower():
                    return f"{m}-{year}"
            return s

        if "-" in s and len(s.split("-")) == 3:
            d = date_type.fromisoformat(s)
            return f"{months[d.month - 1]}-{d.year}"

        d = date_type.fromisoformat(s)
        return f"{months[d.month - 1]}-{d.year}"
    except (ValueError, TypeError):
        return s


def fetch_dsu_monthly_summary(db_session=None) -> Dict[str, Any]:
    """Report season receipts and Google spend by month without rewriting historical data."""
    end_date = dsu_season_spend_end()
    google_spend_map = defaultdict(float)
    if end_date >= DSU_SEASON_START:
        google_spend_map[_normalize_month_key(DSU_SEASON_START)] = 0.0
    for day, _, spend in _fetch_dsu_season_daily_spend(DSU_SEASON_START, end_date):
        google_spend_map[_normalize_month_key(day)] += spend
    meta_rows, _, meta_error = _fetch_dsu_meta(DSU_SEASON_START, end_date)
    meta_spend_map = defaultdict(float)
    for day, _, spend in meta_rows:
        meta_spend_map[_normalize_month_key(day)] += spend

    budget_entries = [
        {
            "id": entry.id,
            "date": entry.entry_date,
            "amount": entry.amount,
            "invoice": entry.invoice or "",
            "campus": _dsu_budget_campus(entry.campus),
        }
        for entry in _dsu_season_budget_entries(db_session)
    ]

    # Step 3: Collect all month keys
    all_month_keys = google_spend_map.keys() | meta_spend_map.keys()
    for entry in budget_entries:
        mk = _normalize_month_key(entry["date"])
        if mk:
            all_month_keys.add(mk)

    months_order = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
                    "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

    def sort_key(mk):
        try:
            parts = mk.split("-")
            m_name = parts[0]
            year = int(parts[1])
            m_idx = months_order.index(m_name) if m_name in months_order else 0
            return (year, m_idx)
        except (ValueError, IndexError):
            return (9999, 0)

    sorted_months = sorted(all_month_keys, key=sort_key)

    # Step 4: Build monthly summaries
    monthly_summaries = {}
    for mk in sorted_months:
        received_monthly = sum(
            e["amount"] for e in budget_entries
            if _normalize_month_key(e["date"]) == mk
        )
        google_spend = google_spend_map.get(mk, 0.0)
        meta_spend = meta_spend_map.get(mk, 0.0)
        total_spend = round(google_spend + meta_spend)
        available_balance = round(received_monthly - google_spend - meta_spend)

        monthly_summaries[mk] = {
            "month_key": mk,
            "received_monthly": round(received_monthly),
            "google_spend": round(google_spend),
            "meta_spend": None if meta_error else round(meta_spend),
            "total_spend": total_spend,
            "available_balance": available_balance,
        }

    # Step 5: Build table rows (one row per budget entry, virtual rows for months with no entries)
    table7_rows = []
    for mk in sorted_months:
        summary = monthly_summaries[mk]
        entries_for_month = [e for e in budget_entries if _normalize_month_key(e["date"]) == mk]
        entries_for_month.sort(key=lambda e: (e["date"], 0 if e["campus"] == "Campus 4" else 1))

        if not entries_for_month:
            year_part = mk.split("-")[1] if "-" in mk else "2026"
            m_name = mk.split("-")[0] if "-" in mk else "Jan"
            m_idx = months_order.index(m_name) if m_name in months_order else 0
            virtual_date = max(f"{year_part}-{m_idx + 1:02d}-01", DSU_SEASON_START)
            table7_rows.append({
                "id": f"virtual_{mk}",
                "date": virtual_date,
                "amount": 0,
                "invoice": "-",
                "campus": "-",
                "is_virtual": True,
                "is_first_in_month": True,
                "month_rowspan": 1,
                "month_key": mk,
                **summary,
            })
        else:
            for idx, entry in enumerate(entries_for_month):
                table7_rows.append({
                    "id": entry["id"],
                    "date": entry["date"],
                    "amount": entry["amount"],
                    "invoice": entry["invoice"] or "-",
                    "campus": entry["campus"],
                    "is_virtual": False,
                    "is_first_in_month": (idx == 0),
                    "month_rowspan": len(entries_for_month),
                    "month_key": mk,
                    **summary,
                })

    grand_total_amount = sum(e["amount"] for e in budget_entries)
    grand_total_google = sum(google_spend_map.values())
    grand_total_meta = sum(meta_spend_map.values())
    grand_total_total_spend = grand_total_google + grand_total_meta
    grand_total_balance = round(grand_total_amount - grand_total_total_spend)

    return {
        "spend_start": DSU_SEASON_START,
        "spend_end": end_date,
        "meta_error": meta_error,
        "rows": table7_rows,
        "grand_total": {
            "amount": round(grand_total_amount),
            "google_spend": round(grand_total_google),
            "meta_spend": None if meta_error else round(grand_total_meta),
            "total_spend": round(grand_total_total_spend),
            "available_balance": round(grand_total_balance),
        },
    }


def _fetch_legacy_spend(start_date: str, end_date: str) -> Dict[str, float]:
    """Fetch hardcoded legacy spend (old Google Ads account, Nov-25 to Mar-26).
    Returns {course: spend_float}."""
    from backend.db.database import SessionLocal
    from backend.db.models import DsuLegacySpend

    db = SessionLocal()
    try:
        entries = db.query(DsuLegacySpend).all()
        course_spend = defaultdict(float)
        for entry in entries:
            # Month is stored as "2025-11" format; check if it overlaps with requested range
            entry_month_start = entry.month + "-01"
            # Simple check: if the month falls within [start_date, end_date]
            if entry.month >= start_date[:7] and entry.month <= end_date[:7]:
                course_spend[entry.course] += entry.spend
        return dict(course_spend)
    except Exception as e:
        logger.warning(f"Legacy spend fetch failed: {e}")
        return {}
    finally:
        db.close()


def fetch_dsu_cumulative_range(start_date: str, end_date: str) -> List[Dict[str, Any]]:
    """Fetch cumulative course performance for a date range (Table 2).

    For the default "from inception to yesterday" range, the exact historical
    raw data is used so the report matches the client's shared report.

    For custom ranges, spend = legacy spend (old account, Nov-25 to Mar-26) +
    live Google Ads spend (current account, Apr-26 onwards) with GST applied
    from 19-Jun-2026.

    Returns list of {course, leads, cpl, spend} sorted by spend desc.
    Only courses with spend > 0 or leads > 0 are included."""
    if end_date >= DSU_SEASON_START:
        return _fetch_dsu_season_performance(start_date, end_date)

    from datetime import date as date_type

    yesterday = (date_type.today() - __import__('datetime').timedelta(days=1)).isoformat()
    is_default_range = (start_date == DSU_INCEPTION_DATE and end_date == yesterday)

    if is_default_range:
        # Default range: merge old-account historical spend (from Excel) +
        # new-account live API spend + leads from LSQ mirror.
        from backend.db.database import SessionLocal
        from backend.db.models import DsuTable2Historical

        # Live API spend (new account, Apr-26 onwards, GST-adjusted)
        live_spend = _fetch_google_ads_spend_safe(DSU_NEW_ACCOUNT_START, end_date)

        db = SessionLocal()
        try:
            historical = db.query(DsuTable2Historical).all()
            # old-account cumulative spend per course
            old_spend_by_course = {h.course: h.spend for h in historical}
        finally:
            db.close()

        # Leads from LSQ mirror (inception to yesterday)
        lead_data = _fetch_lsq_leads(start_date, end_date, account_id=1)

        # Merge spend: old-account historical + new-account live
        merged_spend = defaultdict(float)
        for course, spend in old_spend_by_course.items():
            merged_spend[course] += spend
        for course, spend in live_spend.items():
            merged_spend[course] += spend

        # Build rows
        rows = []
        all_courses = set(DSU_COURSES) | set(merged_spend.keys()) | set(lead_data.keys())
        for course in all_courses:
            spend = round(merged_spend.get(course, 0))
            leads = lead_data.get(course, 0)
            if spend <= 0 and leads <= 0:
                continue
            cpl = round(spend / leads) if leads else None
            rows.append({"course": course, "leads": leads, "cpl": cpl, "spend": spend})

        rows.sort(key=lambda r: -r["spend"])
        return rows

    # Custom range: compute from legacy + live API
    live_spend = _fetch_google_ads_spend_safe(start_date, end_date)
    legacy_spend = _fetch_legacy_spend(start_date, end_date)
    
    merged_spend = defaultdict(float)
    for course, spend in legacy_spend.items():
        merged_spend[course] += spend
    for course, spend in live_spend.items():
        merged_spend[course] += spend
    
    lead_data = _fetch_lsq_leads(start_date, end_date, account_id=1)

    rows = []
    all_courses = set(DSU_COURSES) | set(merged_spend.keys()) | set(lead_data.keys())
    for course in all_courses:
        spend = round(merged_spend.get(course, 0))
        leads = lead_data.get(course, 0)
        if spend <= 0 and leads <= 0:
            continue
        cpl = round(spend / leads) if leads else None
        rows.append({"course": course, "leads": leads, "cpl": cpl, "spend": spend})

    rows.sort(key=lambda r: -r["spend"])
    return rows
