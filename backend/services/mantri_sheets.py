"""Write the Mantri Meta rollup and daily breakdown in one Sheets transaction."""
from datetime import date, timedelta
import json
import os

from backend.services.mantri_performance import INCEPTION, build_section

SPREADSHEET_ID = "12BHH2rGLIyWUUBxslI0M5bKc_Sd8nKGOoYcoMh9gLH8"
MIS_TAB, DAILY_TAB = 0, 1050812622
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


def build_updates(insights, today, existing_total):
    days = (today - INCEPTION).days + 1
    last_day_row = 3 + days
    total_index = last_day_row
    if total_index < existing_total:
        raise ValueError("Day Wise already includes a later date.")
    rows = []
    for offset in range(days):
        day = INCEPTION + timedelta(days=offset)
        metrics = build_section(insights, day, day)["total"]
        row_number = 4 + offset
        rows.append([(day - SHEETS_EPOCH).days, metrics["leads"],
                     f'=IF(C{row_number}=0,"",E{row_number}/C{row_number})', metrics["meta_spend"]])
    total_row = total_index + 1
    rows.append(["TOTAL", f"=SUM(C4:C{last_day_row})",
                 f'=IF(C{total_row}=0,"",E{total_row}/C{total_row})', f"=SUM(E4:E{last_day_row})"])

    requests = []
    if total_index > existing_total:
        requests.extend([_copy_format(existing_total, total_index),
                         _copy_format(3, existing_total, total_index - existing_total)])
    requests.extend([
        _values(DAILY_TAB, 3, 1, rows),
        _values(MIS_TAB, 2, 1, [[f"{INCEPTION:%d %b %Y} – {today:%d %b %Y} (IST, today provisional)"]]),
        _values(MIS_TAB, 3, 1, [["Scope", "Result type", "Results", "Cost per result", "Amount spent"]]),
        _values(MIS_TAB, 4, 1, [
            ["Mantri Webcity Meta ad account", "Meta leads", f"='Day Wise'!C{total_row}",
             '=IF(D5=0,"",F5/D5)', f"='Day Wise'!E{total_row}"],
            ["TOTAL (Leads)", "-", "=D5", '=IF(D6=0,"",F6/D6)', "=F5"],
        ]),
    ])
    return requests


def sync_meta_sheet(insights, today, account):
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
    sheets = build("sheets", "v4", credentials=credentials, cache_discovery=False).spreadsheets()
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
                       body={"requests": build_updates(insights, today, totals[0])}).execute()
