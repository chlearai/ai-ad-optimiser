"""Read DSU campaign delivery and daily spend from its linked Meta account."""

import logging
import re
import time
from functools import lru_cache

logger = logging.getLogger("AdOptima")


def fetch(start, end, *, brand="DSU"):
    from backend.db.database import SessionLocal
    from backend.db.models import Account
    from backend.services.connectors import get_meta_access_token

    if end < start:
        return [], {}, None
    try:
        with SessionLocal() as db:
            account = db.query(Account).filter_by(name=brand).one_or_none()
            if account is None or not account.has_meta or not account.meta_is_live or not account.meta_external_id:
                return [], {}, f"Meta Ads is not connected for {brand}."
            token = get_meta_access_token(account)
            if not token:
                return [], {}, "Meta Ads credentials are unavailable."
            account_id = "act_" + account.meta_external_id.strip().removeprefix("act_")
        return _read(account_id, token, start, end, int(time.monotonic() // 120), brand)
    except Exception as exc:
        logger.warning("%s Meta reporting fetch failed (%s)", brand, type(exc).__name__)
        return [], {}, "Meta spend is unavailable. Combined spend shows the available Google figures."


@lru_cache(maxsize=32)
def _read(account_id, token, start, end, cache_window, brand="DSU"):
    from facebook_business.api import FacebookAdsApi, FacebookSession
    from facebook_business.adobjects.adaccount import AdAccount
    from backend.services.lsq_mirror import shared_paid_campaign_course

    brand_tokens = {"DSI", "DNS", "DSCE", "DSIT", "DSCA", "DSCASC"} if brand == "DSI" else {"DSU"}
    api = FacebookAdsApi(FacebookSession(access_token=token, timeout=12))
    account = AdAccount(account_id, api=api)
    if account.api_get(fields=["currency"]).get("currency") != "INR":
        raise ValueError("DSU Meta ad account is not denominated in INR")
    campaigns = {}
    statuses = {}
    for item in account.get_campaigns(fields=["id", "name", "status"]):
        name = item.get("name") or ""
        if not brand_tokens.intersection(re.findall(r"[A-Z0-9]+", name.upper())):
            continue
        course = shared_paid_campaign_course(name, is_dsi=brand == "DSI")
        if course is None:
            continue
        campaigns[str(item["id"])] = course
        status = {"ACTIVE": "Live", "PAUSED": "Paused"}.get(item.get("status"))
        if status and statuses.get(course) != "Live":
            statuses[course] = status

    rows = []
    for item in account.get_insights(
        fields=["campaign_id", "campaign_name", "date_start", "spend"],
        params={"level": "campaign", "time_increment": 1,
                "time_range": {"since": start, "until": end}},
    ):
        course = campaigns.get(str(item.get("campaign_id")))
        # Spend can survive an archived campaign disappearing from the campaign list.
        if course is None:
            name = item.get("campaign_name") or ""
            if brand_tokens.intersection(re.findall(r"[A-Z0-9]+", name.upper())):
                course = shared_paid_campaign_course(name, is_dsi=brand == "DSI")
        day = item.get("date_start") or ""
        if course and start <= day <= end:
            rows.append((day, course, float(item.get("spend") or 0)))
    return rows, statuses, None
