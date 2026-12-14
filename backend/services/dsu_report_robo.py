"""On-demand DSU report workbook produced from InsightDesk's existing data."""

from io import BytesIO

SLUG = "dsu-reports"

PROMPT = """You are the DSU reporting agent for InsightDesk. Generate the four DSU reports below using DSU’s Google Ads, Meta Ads, LeadSquared, and budget receipt data.

Reporting dates
- Use India Standard Time (IST).
- The current season starts on 2 December 2026.
- Default Daily Performance to yesterday. Default Cumulative Performance, Applications, Budget, and Monthly Summary to 2 December 2026 through yesterday.
- Show the exact dates in each report. Compare totals only for matching date ranges.

Lead and application attribution
- In LeadSquared, CHL-GGL means Google Ads and CHL-Meta means Meta Ads. Check Source and Student Source.
- For these shared tags, use Source Campaign to identify the course. Exclude campaigns explicitly belonging to DSI. If the course cannot be resolved, show Unmapped and retain the lead in the DSU total.
- Continue supporting the existing DSU source tags and course mappings.
- Report CHL-Meta leads and applications separately from Google using LeadSquared.

Spend and totals
- Reconcile spend from each channel across the four reports. Apply 18% GST to current-season Google Ads spend once. Use Meta Ads Manager spend before additional GST.
- Calculate totals from the underlying amounts before rounding to whole rupees. Check that Google Spend agrees across reports using the same dates.
- Distinguish a genuine zero from unavailable data. Flag missing data and reconciliation differences.

1. Course Performance
   Show Daily Performance and Cumulative Performance by course.
   Columns: Course, Google Leads, Meta Leads, Total Leads, CPL, Google Spend, Meta Spend, Total Spend.
   CPL = total spend divided by reported leads. Show a dash if there are zero leads.
   Keep CPL before Spend in both tables and their PDF exports.

2. Applications by Campus/Program
   Columns: Course, Submitted Appls., Google Appls., Meta Appls., CPA,
   Google Spend, Meta Spend, Total Spend, Planning Target.
   Submitted Appls. = Google Appls. + Meta Appls.
   Count records attributed to either channel at Application Submitted, Application Fee Paid,
   Partially Paid, or Enrolled. CPA = total spend divided by Submitted Appls.
   Use the configured 2027–28 planning targets: 325 for Campus 4 and
   185 for Campus 3, for a total of 510.

3. Budget by Campus/Program
   Show Google and Meta status and spend separately. A course with an enabled
   Google campaign shows Live even at ₹0 spend. Keep spend already incurred
   by paused campaigns in the totals.
   Show campus receipts, total spend, and remaining balance.
   Remaining balance = campus receipts minus total spend.

4. Monthly Summary
   Group current-season receipts and spend by month. Show Date, Amount,
   Received Monthly, Invoice #, Campus, Google Spend, Meta Spend, Total Spend,
   and Available Balance. Available Balance = monthly receipts minus total spend.
   Show the grand total and retain negative balances where spend exceeds receipts."""


def _append(sheet, values, *, bold=False):
    from openpyxl.styles import Font, PatternFill

    sheet.append(values)
    for cell in sheet[sheet.max_row]:
        if isinstance(cell.value, str):
            cell.data_type = "s"
        if bold:
            cell.font = Font(bold=True, color="153463")
            cell.fill = PatternFill("solid", fgColor="E6F0FE")


def _section(sheet, title, headers, rows):
    _append(sheet, [title], bold=True)
    _append(sheet, headers, bold=True)
    for row in rows:
        _append(sheet, row)
    sheet.append([])


def _campuses(report):
    for campus in (4, 3):
        yield f"Campus {campus}", [*report[f"campus{campus}_rows"], report[f"campus{campus}_total"]]
    if report.get("other_rows"):
        yield "Without a campus assignment", report["other_rows"]
    yield "All campuses", [report["grand_total"]]


def _performance_rows(report):
    for row in [*report["rows"], {"course": "Total", **report["total"]}]:
        yield (row["course"], row.get("google_leads", row["leads"]), row.get("meta_leads", 0),
               row["leads"], row["cpl"] if row["leads"] else "—",
               row.get("google_spend", row["spend"]), row.get("meta_spend"), row["spend"])


def _application_rows(rows):
    for row in rows:
        yield (row["course"], row.get("submitted"), row.get("google_submitted"), row.get("meta_submitted"),
               row.get("cpa") if row.get("submitted") else "—", row.get("google_spend", row["spend"]),
               row.get("meta_spend"), row["spend"], row.get("target"))


def _budget_rows(rows):
    for row in rows:
        yield (row["course"], row.get("status"), row.get("meta_status"), row.get("google_spend", row["spend"]),
               row.get("meta_spend"), row["spend"],
               row.get("budget"), row.get("remaining"))


def _monthly_rows(report):
    for row in report["rows"]:
        first = row.get("is_first_in_month", True)
        yield (row["date"], row.get("amount"), row.get("received_monthly") if first else None,
               row.get("invoice"), row.get("campus"), row.get("google_spend") if first else None,
               row.get("meta_spend") if first else None, row.get("total_spend") if first else None,
               row.get("available_balance") if first else None)
    total = report["grand_total"]
    yield ("Grand Total", total.get("amount"), total.get("amount"), None, None,
           total["google_spend"], total.get("meta_spend"), total.get("total_spend"), total.get("available_balance"))


def generate_workbook(db):
    from openpyxl import Workbook
    from openpyxl.utils import get_column_letter
    from backend.routes.dsu_report import dsu_performance
    from backend.services import dsu_data

    start, end = dsu_data.DSU_SEASON_START, dsu_data.dsu_season_spend_end()
    performance = dsu_performance(t1_start=end, t1_end=end, t2_start=start, t2_end=end, db=db, user=None)
    applications = dsu_data.fetch_dsu_application_mis(start, end)
    budget = dsu_data.fetch_dsu_budget_mis(start, end, db_session=db)
    monthly = dsu_data.fetch_dsu_monthly_summary(db_session=db)
    summary_rows = (
        performance["cumulative"]["total"], applications["grand_total"],
        budget["grand_total"], monthly["grand_total"],
    )
    totals = {(row.get("google_spend", row.get("spend")), row.get("meta_spend")) for row in summary_rows}
    meta_errors = dict.fromkeys(
        report.get("meta_error") for report in
        (performance["daily"]["total"], performance["cumulative"]["total"], applications, budget, monthly)
        if report.get("meta_error")
    )

    workbook = Workbook()
    workbook.remove(workbook.active)
    note = "Amounts in INR. Google spend includes 18% GST. Meta spend is as reported by Ads Manager."

    def sheet(title):
        tab = workbook.create_sheet(title)
        _append(tab, [f"DSU | {title}"], bold=True)
        _append(tab, [f"Season period (IST): {start} through {end}"])
        _append(tab, [note])
        for message in meta_errors:
            _append(tab, [message], bold=True)
        if len(totals) != 1:
            _append(tab, ["Channel spend differs across reports for the same period. Refresh and check the source totals."], bold=True)
        return tab

    tab = sheet("Course Performance")
    headers = ("Course", "Google Leads", "Meta Leads", "Total Leads", "CPL", "Google Spend", "Meta Spend", "Total Spend")
    _section(tab, f"Daily Performance ({end})", headers, _performance_rows(performance["daily"]))
    _section(tab, "Cumulative Performance", headers, _performance_rows(performance["cumulative"]))

    tab = sheet("Applications")
    headers = ("Course", "Submitted Appls.", "Google Appls.", "Meta Appls.", "CPA", "Google Spend",
               "Meta Spend", "Total Spend", "Planning Target")
    for campus, rows in _campuses(applications):
        _section(tab, campus, headers, _application_rows(rows))

    tab = sheet("Budget")
    headers = ("Course", "Google Status", "Meta Status", "Google Spend", "Meta Spend",
               "Total Spend", "Campus Budget", "Campus Remaining")
    for campus, rows in _campuses(budget):
        _section(tab, campus, headers, _budget_rows(rows))

    tab = sheet("Monthly Summary")
    _section(tab, "Monthly receipts and spend", ("Date", "Amount", "Received Monthly", "Invoice #", "Campus",
             "Google Spend", "Meta Spend", "Total Spend", "Available Balance"), _monthly_rows(monthly))

    for tab in workbook:
        tab.freeze_panes = "B4"
        tab.column_dimensions["A"].width = 34
        for col in range(2, tab.max_column + 1):
            tab.column_dimensions[get_column_letter(col)].width = 20
    output = BytesIO()
    workbook.save(output)
    return f"DSU_Reports_{end}.xlsx", output.getvalue()
