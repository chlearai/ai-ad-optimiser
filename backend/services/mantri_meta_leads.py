"""Read the Mantri Instant Form through Meta and write only its reporting workbook."""
from collections import Counter
from datetime import datetime, timedelta
import os
import re
import time

import requests

from backend.services.mantri_performance import INCEPTION, IST
from backend.services.mantri_sheets import (
    DAILY_TAB, LEAD_TAB, SPREADSHEET_ID, build_updates, sheets_client,
)

ACCOUNT = "659767289051926"
PAGE = "142850505725580"
FIELDS = (
    "which_home_are_you_looking_for?", "what_is_your_budget?",
    "when_are_you_planning_to_buy?", "when_would_you_like_to_visit_webcity?",
    "full_name", "phone_number", "email",
)
HEADERS = ("created_time", *FIELDS, "REMARKS", "ADDED TO CRM ?", "Meta submission ID")


def submission_id(value):
    if not isinstance(value, str) or not re.fullmatch(r"(?:l:)?[0-9]+", value):
        raise ValueError("Invalid Meta submission ID")
    return value.removeprefix("l:")


class MetaReadError(RuntimeError):
    pass


def graph_get(path, token, params):
    version = os.getenv("MANTRI_META_GRAPH_VERSION", "v25.0")
    for delay in (2, 8, 0):
        try:
            response = requests.get(
                f"https://graph.facebook.com/{version}/{path}",
                headers={"Authorization": f"Bearer {token}"}, params=params, timeout=30,
            )
            payload = response.json()
        except (requests.RequestException, ValueError) as exc:
            message = 'Meta transport '+type(exc).__name__
        else:
            if response.ok and "error" not in payload:
                return payload
            error = payload.get('error', {})
            code = error.get('code')
            message = f"Meta HTTP {response.status_code}, code {code}/{error.get('error_subcode',0)}"
            if response.status_code < 500 and not error.get('is_transient'):
                raise MetaReadError(message)
        if delay:
            time.sleep(delay)
    raise MetaReadError(message)


def graph_rows(path, token, fields):
    cursor = None
    seen_cursors = set()
    while True:
        params = {"fields": fields, "limit": 100}
        if cursor:
            params["after"] = cursor
        payload = graph_get(path, token, params)
        yield from payload["data"]
        paging = payload.get("paging", {})
        if not paging.get("next"):
            return
        cursor = paging.get("cursors", {}).get("after")
        if not cursor or cursor in seen_cursors:
            raise ValueError("Invalid pagination from Meta")
        seen_cursors.add(cursor)


def lead_token(account):
    from backend.services.connectors import get_meta_access_token
    return os.getenv("MANTRI_META_LEADS_TOKEN") or get_meta_access_token(account)


def account_records(token):
    # Ad edges include forms omitted from the creative's object_story_spec.
    fields = "id,created_time,ad_id,field_data"
    ads = list(graph_rows(f"act_{ACCOUNT}/ads", token, f"id,leads.limit(100){{{fields}}}"))
    if not ads:
        raise ValueError("Empty Webcity ad inventory")
    for item in ads:
        ad = item["id"]
        page = item.get("leads", {})
        # Re-read the complete edge only for an ad with more than one page.
        records = (graph_rows(f"{ad}/leads", token, fields)
                   if page.get("paging", {}).get("next") else page.get("data", []))
        for row in records:
            if str(row.get("ad_id")) != ad:
                raise ValueError("Unexpected ad in Webcity lead response")
            yield row


def fetch_submissions(token, today):
    leads = {}
    for record in account_records(token):
        if not record.get("field_data"):
            raise ValueError("Meta lead field data unavailable")
        stamp = datetime.fromisoformat(record["created_time"])
        if stamp.utcoffset() is None:
            raise ValueError("Meta lead timestamp has no timezone")
        stamp = stamp.astimezone(IST)
        if not INCEPTION <= stamp.date() <= today:
            continue
        fields = {field["name"]: "; ".join(field.get("values", [])) for field in record["field_data"]}
        if not (fields.get("phone_number") or fields.get("email")):
            raise ValueError("Review new Webcity form contact fields")
        key = submission_id(record["id"])
        row = [stamp.isoformat(), *[fields.get(name, "") for name in FIELDS], "", "", key]
        if key in leads and leads[key] != row:
            raise ValueError("Conflicting Meta submission")
        leads[key] = row
    return leads


def workbook_rows(sheets, today):
    # Fetch only tab properties and grid dimensions.
    metadata = sheets.get(
        spreadsheetId=SPREADSHEET_ID, fields="properties(title),sheets(properties(sheetId,title,gridProperties))",
    ).execute()
    tabs = {s["properties"]["sheetId"]: s["properties"] for s in metadata["sheets"]}
    if (metadata["properties"]["title"].strip() != "Mantri Webcity MIS & Lead sheet"
            or any(tabs.get(key, {}).get("title") != title for key, title in
                   ((0, "MIS "), (DAILY_TAB, "Day Wise"), (LEAD_TAB, "LEADS META")))):
        raise ValueError("Unexpected Mantri workbook")
    size = tabs[LEAD_TAB]["gridProperties"]["rowCount"]
    lead_ranges = [f"'LEADS META'!A{start}:K{min(start + 249, size)}" for start in range(1, size + 1, 250)]
    days = (today - INCEPTION).days + 1
    ranges = [*lead_ranges, f"'Day Wise'!B3:E{days + 5}"]
    values = sheets.values().batchGet(
        spreadsheetId=SPREADSHEET_ID, ranges=ranges, valueRenderOption="UNFORMATTED_VALUE",
    ).execute()["valueRanges"]
    rows = {page * 250 + offset: row for page, block in enumerate(values[:-1])
            for offset, row in enumerate(block.get("values", [])) if any(cell != "" for cell in row)}
    return rows, values[-1].get("values", []), size


def sync(sheets, leads, today, insights):
    rows, daily, size = workbook_rows(sheets, today)
    if tuple(rows.get(0, [])) != HEADERS:
        raise ValueError("Unexpected LEADS META headers")
    stored = {}
    last_lead = 0
    for index, row in rows.items():
        if index == 0:
            continue
        if len(row) > 10 and row[10]:
            key = submission_id(row[10])
            if key in stored or not row[0]:
                raise ValueError("Duplicate or undated submission in LEADS META")
            stored[key] = row
            last_lead = max(last_lead, index)
        elif row[0]:
            raise ValueError("Legacy lead without a submission ID needs reconciliation")
    for key in leads.keys() & stored.keys():
        if leads[key][0][:10] != stored[key][0][:10]:
            raise ValueError("Submission date differs between Meta and LEADS META")
    # A nonempty overlap confirms the token can actually retrieve production leads.
    recent = {k for k,r in stored.items() if r[0][:10] >= (today-timedelta(days=30)).isoformat()}
    if recent - leads.keys():
        raise ValueError("Meta coverage incomplete for recent Webcity submissions")
    missing = sorted((leads[key] for key in leads.keys() - stored.keys()), key=lambda row: (row[0], row[-1]))
    last = last_lead + 1
    totals = [i + 2 for i, row in enumerate(daily) if row and row[0] == "TOTAL"]
    if len(totals) != 1 or not daily or daily[0] != ["Day", "Leads", "CPL", "Amount spent"]:
        raise ValueError("Unexpected Day Wise layout")
    updates = build_updates(insights, today, totals[0], daily[1:totals[0] - 2])
    if missing:
        for index in range(last, last + len(missing)):
            if any(str(cell).strip() for cell in rows.get(index, [])):
                raise ValueError("New leads would overwrite existing LEADS META data")
        if last + len(missing) > size:
            updates.insert(0, {"appendDimension": {"sheetId": LEAD_TAB, "dimension": "ROWS", "length": last + len(missing) - size}})
        updates.append({"updateCells": {
            "start": {"sheetId": LEAD_TAB, "rowIndex": last, "columnIndex": 0},
            "fields": "userEnteredValue",
            "rows": [{"values": [{"userEnteredValue": {"stringValue": cell}} if cell else {} for cell in row]}
                     for row in missing],
        }})
    if workbook_rows(sheets, today) != (rows, daily, size):
        raise ValueError("Workbook changed during sync; reconcile on next run")
    sheets.batchUpdate(spreadsheetId=SPREADSHEET_ID, body={"requests": updates}).execute()
    verified, report, _ = workbook_rows(sheets, today)
    actual = [submission_id(row[10]) for i, row in verified.items() if i and len(row) > 10 and row[10]]
    counts = Counter(row[0][:10] for row in (stored | leads).values())
    daily_counts = [counts[(INCEPTION + timedelta(days=offset)).isoformat()]
                    for offset in range((today - INCEPTION).days + 1)]
    expected = stored.keys() | leads.keys()
    mis = sheets.values().get(spreadsheetId=SPREADSHEET_ID, range="'MIS '!D5:D6",
                             valueRenderOption="UNFORMATTED_VALUE").execute()["values"]
    if (set(actual) != expected or len(actual) != len(expected)
            or [row[1] for row in report[1:-1]] != daily_counts
            or report[-1][:2] != ["TOTAL", len(expected)] or mis != [[len(expected)], [len(expected)]]):
        raise ValueError("Mantri lead counts did not verify after the write")
    return len(missing), len(expected)
