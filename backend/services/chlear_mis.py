"""Read-only, date-bound data for the private Railway MIS worker."""
import hashlib
import os
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException


def bundle(db, supplied, ident, action):
    digest = os.getenv("CHLEAR_MIS_DIGEST", "").strip()
    if not digest or not secrets.compare_digest(digest, hashlib.sha256(supplied.encode()).hexdigest()):
        raise HTTPException(403, "Invalid MIS key")
    today = datetime.now(timezone(timedelta(hours=5, minutes=30))).date()
    is_dsi = ident == "chlear-dsi-mis-" + today.isoformat()
    if (not is_dsi and ident != "chlear-mis-" + today.isoformat()) or action not in ("bundle", "check"):
        raise HTTPException(409, "Invalid MIS request")
    from backend.db.mini_robos_models import RoboAgent
    agent = db.query(RoboAgent).filter_by(slug="dsu-reports").one_or_none()
    if not agent or agent.paused:
        return {"state": "paused"}
    if action == "check":
        return {"state": "ready"}
    from backend.routes.dsu_report import dsu_performance
    from backend.services.dsu_data import fetch_dsu_application_mis
    end = (today - timedelta(days=1)).isoformat()
    start = (today - timedelta(days=2)).isoformat() if today.weekday() == 0 else end
    if is_dsi:
        return dsi_bundle(db, start, end)
    perf = dsu_performance(start, end, None, None, db, None)
    apps = fetch_dsu_application_mis(perf["t2_start"], perf["t2_end"])
    if (perf["spend_fetch_error"] or apps["meta_error"] or perf["t2_end"] != end
            or perf["t1_start"] != start or perf["t1_end"] != end
            or any(perf[k]["total"]["meta_error"] for k in ("daily", "cumulative"))):
        raise HTTPException(503, "Incomplete MIS")
    fields = ("course", "meta_leads", "google_leads", "leads", "cpl", "google_spend", "meta_spend", "spend")
    app_fields = ("course", "submitted", "google_submitted", "meta_submitted", "cpa", *fields[5:])
    def table(rows, total, keys):
        return [[row.get(k) for k in keys] for row in [*rows, total]]
    return dict(state="ready", start=start, end=end, inception=perf["t2_start"],
                daily=table(perf["daily"]["rows"], perf["daily"]["total"], fields),
                cumulative=table(perf["cumulative"]["rows"], perf["cumulative"]["total"], fields),
                campuses=[table(apps[k+"_rows"], apps[k+"_total"], app_fields) for k in ("campus4", "campus3")],
                other=table(apps["other_rows"], apps["grand_total"], app_fields))


def dsi_bundle(db, start, end):
    from backend.routes.dsi_report import dsi_performance
    from backend.services.dsi_data import fetch_dsi_application_mis

    perf = dsi_performance(start, end, None, end, db, None)
    inception = perf["t2_start"]
    apps = fetch_dsi_application_mis(inception, end)
    if (inception > end or perf["t1_start"] != start or perf["t1_end"] != end
            or perf["t2_end"] != end or apps["meta_error"]
            or any(perf[key]["meta_error"] for key in ("daily", "cumulative"))):
        raise HTTPException(503, "Incomplete DSI MIS")

    def performance_rows(key):
        table = perf[key]
        return [[row.get(field) for field in (
            "course", "meta_leads", "google_leads", "leads", "cpl",
            "google_spend", "meta_spend", "spend",
        )] for row in [*table["rows"], {"course": "TOTAL", **table["total"]}]]

    applications = [[row.get(field) for field in (
        "course", "submitted", "google_submitted", "meta_submitted", "cpa",
        "google_spend", "meta_spend", "spend",
    )] for row in [*apps["rows"], apps["grand_total"]]]
    return dict(state="ready", start=start, end=end, inception=inception,
                daily=performance_rows("daily"), cumulative=performance_rows("cumulative"),
                applications=applications)
