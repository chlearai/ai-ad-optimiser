"""Write the Mantri Meta rollup and daily breakdown in one Sheets transaction."""
from datetime import date, timedelta
import json
import os

from backend.services.mantri_performance import INCEPTION, build_section

SPREADSHEET_ID = "12BHH2rGLIyWUUBxslI0M5bKc_Sd8nKGOoYcoMh9gLH8"
MIS_TAB, DAILY_TAB, LEAD_TAB = 0, 1050812622, 152362611
SHEETS_EPOCH = date(1899, 12, 30)


def _grid(tab, row, column, height, width):
    return {"sheetId": tab, "startRowIndex": row, "endRowIndex": row + height,
            "startColumnIndex": column, "endColumnIndex": column + width}


def _values(tab, row, column, rows):
    def encode(value):
        if value is None:
            return {}
        field = ("formulaValue" if value.startswith("=") else "stringValue") if isinstance(value, str) else "numberValue"
        return {"userEnteredValue": {field: value}}

    return {"updateCells": {"range": _grid(tab, row, column, len(rows), len(rows[0])),
                            "rows": [{"values": [encode(value) for value in row]} for row in rows],
                            "fields": "userEnteredValue"}}


def _copy_format(source, target, height=1):
    return {"copyPaste": {"source": _grid(DAILY_TAB, source, 1, 1, 4),
                          "destination": _grid(DAILY_TAB, target, 1, height, 4),
                          "pasteType": "PASTE_FORMAT"}}


def build_updates(insights, today, existing_total, existing_days=()):
    days = (today - INCEPTION).days + 1
    last_day_row = 3 + days
    total_index = last_day_row
    if total_index < existing_total:
        raise ValueError("Day Wise already includes a later date.")
    rows = []
    for offset in range(days):
        day = INCEPTION + timedelta(days=offset)
        row_number = 4 + offset
        recorded = existing_days[offset] if offset < len(existing_days) else []
        serial = (day - SHEETS_EPOCH).days
        if recorded and recorded[0] != serial:
            raise ValueError("Unexpected date in Day Wise")
        spend = build_section(insights, day, day)["total"]["meta_spend"] if any(
            item["date_start"] == day.isoformat() for item in insights
        ) else (recorded[3] if len(recorded) > 3 and isinstance(recorded[3], (int, float)) else None)
        ids = "'LEADS META'!$K$2:$K"
        dates = "'LEADS META'!$A$2:$A"
        count = (
            f'=IFNA(ROWS(UNIQUE(FILTER(ARRAYFORMULA(REGEXREPLACE(TO_TEXT({ids}),"^l:","")),'
            f'ARRAYFORMULA(LEFT({dates},10))=TEXT(B{row_number},"yyyy-mm-dd"),{ids}<>""))),0)'
        )
        rows.append([serial, count, f'=IF(OR(C{row_number}=0,E{row_number}=""),"",E{row_number}/C{row_number})', spend])
    total_row = total_index + 1
    coverage = [INCEPTION + timedelta(days=i) for i, row in enumerate(rows) if row[3] is not None]
    coverage_label = f"Recorded spend through {coverage[-1]:%d %B}" if coverage else "Spend pending"
    if coverage and coverage[-1] == today:
        coverage_label += " (provisional)"
    rows.append(["TOTAL", f"=SUM(C4:C{last_day_row})",
                 f'=IF(OR(C{total_row}=0,COUNTIFS(C4:C{last_day_row},">0",E4:E{last_day_row},"")>0),"",E{total_row}/C{total_row})',
                 f"=SUM(E4:E{last_day_row})"])

    requests = []
    if total_index > existing_total:
        requests.extend([_copy_format(existing_total, total_index),
                         _copy_format(3, existing_total, total_index - existing_total)])
    requests.append(_values(DAILY_TAB, 3, 1, rows))
    freeze = max(3, last_day_row - 4)
    requests.append({"updateSheetProperties": {
        "properties": {"sheetId": DAILY_TAB, "gridProperties": {"frozenRowCount": freeze}},
        "fields": "gridProperties.frozenRowCount",
    }})
    for start, end, hidden in ((0, 3, False), (3, freeze, True), (freeze, total_row, False)):
        if start < end:
            requests.append({"updateDimensionProperties": {
                "range": {"sheetId": DAILY_TAB, "dimension": "ROWS", "startIndex": start, "endIndex": end},
                "properties": {"hiddenByUser": hidden}, "fields": "hiddenByUser",
            }})
    requests.extend([
        _values(MIS_TAB, 2, 1, [[f"{INCEPTION:%d %b %Y} – {today:%d %b %Y} (IST). {coverage_label}."]]),
        _values(MIS_TAB, 3, 1, [["Scope", "Result type", "Results", "Cost per result", "Amount spent"]]),
        _values(MIS_TAB, 4, 1, [
            ["Mantri Webcity Meta ad account", "Meta leads", f"='Day Wise'!C{total_row}",
             f'''=IF(ISNUMBER('Day Wise'!D{total_row}),'Day Wise'!D{total_row},"")''', f"='Day Wise'!E{total_row}"],
            ["TOTAL (Leads)", "-", "=D5", '=IF(E5="","",E5)', "=F5"],
        ]),
    ])
    return requests


def sheets_client(account):
    from google.oauth2.service_account import Credentials
    from googleapiclient.discovery import build

    raw = os.getenv("MANTRI_GOOGLE_SA_JSON", "").strip()
    if raw:
        credentials = Credentials.from_service_account_info(
            json.loads(raw), scopes=["https://www.googleapis.com/auth/spreadsheets"])
    else:
        from backend.services.crypto import decrypt
        from backend.services.excel_to_sheets import _get_sheets_credentials

        config = json.loads(decrypt(account.crm_credentials)) if account.crm_credentials else {}
        credentials = _get_sheets_credentials(config.get("sheets_refresh_token"))
    return build("sheets", "v4", credentials=credentials, cache_discovery=False).spreadsheets()


def sync_meta_sheet(insights, today, account):
    sheets = sheets_client(account)
    days = (today - INCEPTION).days + 1
    ranges = ["'MIS '!B4:F6", f"'Day Wise'!B3:E{4 + days}"]
    result = sheets.values().batchGet(spreadsheetId=SPREADSHEET_ID, ranges=ranges,
                                      valueRenderOption="UNFORMATTED_VALUE").execute()
    mis, daily = (item.get("values", []) for item in result["valueRanges"])
    totals = [i + 2 for i, row in enumerate(daily) if row and row[0] == "TOTAL"]
    if (not mis or len(mis) != 3 or not mis[0] or mis[0][0] not in ("Campaign name", "Scope")
            or not daily or daily[0][:4] != ["Day", "Leads", "CPL", "Amount spent"]
            or len(totals) != 1 or any(any(str(cell).strip() for cell in row) for row in daily[totals[0] - 1:])):
        raise ValueError("The Mantri MIS or Day Wise tab layout has changed.")
    sheets.batchUpdate(spreadsheetId=SPREADSHEET_ID,
                       body={"requests": build_updates(insights, today, totals[0], daily[1:totals[0] - 2])}).execute()
