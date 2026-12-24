"""
DSU course performance report: live data from Google Ads + LeadSquared.
"""
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session
from backend.db.database import get_db
from backend.db.models import Account, DsuBudgetEntry
from backend.routes.auth import get_current_user_required
from backend.services.activity_log import log_activity
from backend.services.dsu_data import (
    fetch_dsu_daily, fetch_dsu_cumulative,
    fetch_dsu_daily_range, fetch_dsu_cumulative_range,
    _fetch_google_ads_spend, _fetch_lsq_leads, DSU_COURSES,
    fetch_dsu_lead_pivot, fetch_dsu_application_mis,
    fetch_dsu_budget_mis, fetch_dsu_lead_stages,
    fetch_dsu_monthly_summary,
    DSU_SEASON_START, DsuSeasonSpendUnavailable, dsu_season_spend_end,
)
from pydantic import BaseModel
from typing import Optional, Literal
from datetime import date, datetime

router = APIRouter(prefix="/api/reports", tags=["reports"])


def _intelligence_access(brand: Literal["dsu", "dsi"], response: Response, db=Depends(get_db), user=Depends(get_current_user_required)):
    from backend.db.models import UserAccountAssignment
    account_id = {"dsu": 1, "dsi": 2}[brand]
    response.headers["Cache-Control"] = "private, no-store"
    if user.role not in ("admin", "superadmin"):
        if not user.access_insightdesk or not db.query(UserAccountAssignment).filter_by(
                account_id=account_id, user_id=user.id).first():
            raise HTTPException(403, f"{brand.upper()} InsightDesk access required")
    account = db.query(Account).filter_by(id=account_id).first()
    if not account or account.name.strip().lower() != brand:
        raise HTTPException(404, f"{brand.upper()} account unavailable")
    return account


@router.get("/{brand}/intelligence")
def dsu_intelligence(start: date, end: date, account=Depends(_intelligence_access), db=Depends(get_db)):
    from backend.services.dsu_intelligence import report, IST, intelligence_inception
    if not intelligence_inception(account.id) <= start.isoformat() <= end.isoformat() <= datetime.now(IST).date().isoformat():
        raise HTTPException(400, "Choose a valid range within the current reporting cycle.")
    return report(db, start.isoformat(), end.isoformat(), account.id)


class DsuAuditBatch(BaseModel):
    ids: list[str]


@router.post("/{brand}/intelligence/history")
def dsu_history(batch: DsuAuditBatch, account=Depends(_intelligence_access), db=Depends(get_db)):
    from backend.services.dsu_intelligence import audit
    if not 1 <= len(batch.ids) <= 6 or any(len(pid) > 80 for pid in batch.ids):
        raise HTTPException(400, "Select up to six leads.")
    return audit(db, account, batch.ids)


class DsuContactBatch(DsuAuditBatch):
    reason: str


@router.post("/{brand}/intelligence/contacts")
def dsu_contacts(batch: DsuContactBatch, account=Depends(_intelligence_access), db=Depends(get_db)):
    from backend.services.dsu_intelligence import audit
    if not 1 <= len(batch.ids) <= 6 or any(len(pid) > 80 for pid in batch.ids) or len(batch.reason) > 1610:
        raise HTTPException(400, "Invalid contact selection.")
    return audit(db, account, batch.ids, contact_reason=batch.reason)

@router.post("/{brand}/intelligence/excel")
def dsu_excel(rows: list[dict], layout: str = 'detailed', account=Depends(_intelligence_access), db=Depends(get_db)):
    from backend.services.dsu_lead_excel import export
    return Response(export(db, account, rows, layout),
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Cache-Control": "private, no-store",
                             "Content-Disposition": f'attachment; filename="{account.name.strip().upper()}_Leads.xlsx"'})


# Inception and GST transition dates for DSU
DSU_INCEPTION = DSU_SEASON_START
DSU_GST_TRANSITION = "2026-06-19"
GST_MULTIPLIER = 1.18


def _fmt_inr(n):
    if n is None:
        return "No Leads"
    return "₹" + str(int(round(n))).replace(",", "_").replace("_", ",")


def _pdf_in(n):
    if n is None:
        return "No Leads"
    return f"INR {round(n):,}"


def _pdf_num(n):
    return str(int(n or 0))


def _apply_gst(rows, report_date):
    import datetime

    gst_start = datetime.date.fromisoformat(DSU_GST_TRANSITION)
    report = datetime.date.fromisoformat(report_date)
    include_gst = report >= gst_start
    out = []
    for r in rows:
        spend = r["spend"]
        if include_gst:
            spend = round(spend * GST_MULTIPLIER)
        leads = r["leads"]
        cpl = round(spend / leads) if leads else (r["cpl"] if r["cpl"] is not None else None)
        out.append({"course": r["course"], "leads": leads, "cpl": cpl, "spend": spend, "has_gst": include_gst})
    return out


@router.get("/dsu-performance")
def dsu_performance(
    t1_start: str = Query(None, description="Table 1 start date (YYYY-MM-DD)"),
    t1_end: str = Query(None, description="Table 1 end date (YYYY-MM-DD)"),
    t2_start: str = Query(None, description="Table 2 start date (YYYY-MM-DD)"),
    t2_end: str = Query(None, description="Table 2 end date (YYYY-MM-DD)"),
    db: Session = Depends(get_db),
    user=Depends(get_current_user_required),
):
    account = db.query(Account).filter(Account.name == "DSU").first()
    if not account:
        raise HTTPException(status_code=404, detail="DSU account not found")

    yesterday = dsu_season_spend_end()

    # Table 1 date range — default to yesterday
    t1_start_date = t1_start or yesterday
    t1_end_date = t1_end or yesterday

    # The inception range includes launch day before a previous-day report exists.
    t2_start_date = t2_start or DSU_INCEPTION
    t2_end_date = t2_end or yesterday

    try:
        for day in (t1_start_date, t1_end_date, t2_start_date, t2_end_date):
            if date.fromisoformat(day).isoformat() != day:
                raise ValueError
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="Use YYYY-MM-DD for report dates.") from exc
    if t1_end_date >= DSU_INCEPTION:
        t1_start_date = max(t1_start_date, DSU_INCEPTION)
    if t2_end_date >= DSU_INCEPTION:
        t2_start_date = max(t2_start_date, DSU_INCEPTION)

    try:
        daily_raw = fetch_dsu_daily_range(t1_start_date, t1_end_date)
        cumulative_raw = fetch_dsu_cumulative_range(t2_start_date, t2_end_date)
    except DsuSeasonSpendUnavailable as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    def display_row(row):
        meta_spend = row.get("meta_spend")
        return {
            **row,
            "google_leads": row.get("google_leads", row["leads"]),
            "meta_leads": row.get("meta_leads", 0),
            "google_spend": round(row.get("google_spend", row["spend"])),
            "meta_spend": None if meta_spend is None else round(meta_spend),
            "spend": round(row["spend"]),
        }

    daily = [dict(display_row(r), has_gst=t1_end_date >= DSU_GST_TRANSITION) for r in daily_raw]
    cumulative = [display_row(r) for r in cumulative_raw]

    # Surface Google Ads spend fetch errors to the UI instead of failing silently
    from backend.services.dsu_data import _spend_error_holder
    spend_error = _spend_error_holder.get("message") if _spend_error_holder.get("message") else None

    def totals(rows, end):
        leads = sum(r["leads"] for r in rows)
        spend = sum(r["spend"] for r in rows)
        meta_error = next((r["meta_error"] for r in rows if r.get("meta_error")), None)
        return {
            "leads": leads, "spend": round(spend), "cpl": round(spend / leads) if leads else 0,
            "google_leads": sum(r.get("google_leads", r["leads"]) for r in rows),
            "meta_leads": sum(r.get("meta_leads", 0) for r in rows),
            "google_spend": round(sum(r.get("google_spend", r["spend"]) for r in rows)),
            "meta_spend": None if meta_error or end < DSU_INCEPTION else round(sum(r.get("meta_spend", 0) or 0 for r in rows)),
            "meta_error": meta_error,
        }

    daily_total = totals(daily_raw, t1_end_date)
    cum_total = totals(cumulative_raw, t2_end_date)

    # Data freshness for the lead mirror so users can see when counts were last synced.
    from backend.db.models import LeadSquaredLead
    freshness = (
        db.query(LeadSquaredLead.synced_at)
        .filter(LeadSquaredLead.account_id == account.id)
        .order_by(LeadSquaredLead.synced_at.desc())
        .first()
    )
    freshness_iso = freshness[0].isoformat() + "Z" if freshness and freshness[0] else None

    return {
        "account": account.to_dict() if account else None,
        "t1_start": t1_start_date,
        "t1_end": t1_end_date,
        "t2_start": t2_start_date,
        "t2_end": t2_end_date,
        "inception_date": DSU_INCEPTION,
        "gst_transition_date": DSU_GST_TRANSITION,
        "gst_note": "Spend values before 19-Jun-2026 are without GST. From 19-Jun-2026 onwards, platform cost is multiplied by 1.18.",
        "spend_fetch_error": spend_error,
        "data_freshness": {
            "leads_last_synced_at": freshness_iso,
            "report_generated_at": datetime.utcnow().isoformat() + "Z",
        },
        "daily": {
            "title": f"Daily Performance: {t1_start_date}" + (f" to {t1_end_date}" if t1_start_date != t1_end_date else ""),
            "subtitle": "WITHOUT GST (BASE CAMPAIGN METRICS)" if t1_end_date < DSU_GST_TRANSITION else "WITH GST (18% APPLIED)",
            "rows": daily,
            "total": daily_total,
        },
        "cumulative": {
            "title": f"Cumulative Performance: {t2_start_date} to {t2_end_date}",
            "subtitle": "WITHOUT GST (BASE CAMPAIGN METRICS)" if t2_end_date < DSU_GST_TRANSITION else "WITH GST (18% APPLIED)",
            "rows": cumulative,
            "total": cum_total,
        },
    }


@router.get("/dsu-performance/pdf")
def dsu_performance_pdf(
    table: Literal["daily", "cumulative"] = Query("daily"),
    t1_start: str = Query(None),
    t1_end: str = Query(None),
    t2_start: str = Query(None),
    t2_end: str = Query(None),
    db: Session = Depends(get_db),
    user=Depends(get_current_user_required),
):
    from io import BytesIO
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import cm

    data = dsu_performance(
        t1_start=t1_start,
        t1_end=t1_end,
        t2_start=t2_start,
        t2_end=t2_end,
        db=db,
        user=user,
    )
    section = data["daily" if table == "daily" else "cumulative"]
    rows = section["rows"]
    total = section["total"]

    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        rightMargin=1.5 * cm,
        leftMargin=1.5 * cm,
        topMargin=1.5 * cm,
        bottomMargin=1.5 * cm,
    )
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "dsuTitle",
        parent=styles["Heading1"],
        fontName="Helvetica-Bold",
        fontSize=16,
        alignment=1,
        textColor=colors.HexColor("#1e3a8a"),
        spaceAfter=4,
    )
    sub_style = ParagraphStyle(
        "dsuSub",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=10,
        alignment=1,
        textColor=colors.HexColor("#4338ca"),
        spaceAfter=6,
    )
    note_style = ParagraphStyle(
        "dsuNote",
        parent=styles["Normal"],
        fontSize=8,
        textColor=colors.HexColor("#6b7280"),
        spaceAfter=12,
    )

    elements = []
    elements.append(Paragraph("DSU Course Performance Report", title_style))
    elements.append(Paragraph(section["subtitle"], sub_style))
    elements.append(Paragraph(section["title"], sub_style))
    elements.append(Paragraph("MIS", sub_style))
    elements.append(Paragraph(data["gst_note"], note_style))
    elements.append(Spacer(1, 0.3 * cm))

    table_data = [["Course", "Google Leads", "Meta Leads", "Total Leads", "CPL", "Google Spend", "Meta Spend", "Total Spend"]]
    for r in [*rows, {"course": "TOTAL", **total}]:
        cpl = _pdf_in(r["cpl"]) if r["leads"] else "No Leads"
        meta = _pdf_in(r["meta_spend"]) if r["meta_spend"] is not None else "-"
        table_data.append([r["course"], _pdf_num(r["google_leads"]), _pdf_num(r["meta_leads"]),
                           _pdf_num(r["leads"]), cpl, _pdf_in(r["google_spend"]), meta, _pdf_in(r["spend"])])

    elements.append(Paragraph(total.get("meta_error") or "Meta spend as reported by Ads Manager, before any additional GST.", note_style))
    t = Table(table_data, colWidths=[4.1 * cm, 2.2 * cm, 1.9 * cm, 1.9 * cm, 1.5 * cm, 2.4 * cm, 2.2 * cm, 2.2 * cm])
    t.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#4338ca")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("ALIGN", (0, 0), (0, -1), "LEFT"),
                ("ALIGN", (1, 0), (-1, -1), "RIGHT"),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, 0), 10),
                ("BOTTOMPADDING", (0, 0), (-1, 0), 8),
                ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#c7d2fe")),
                ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#a5b4fc")),
                ("ROWBACKGROUNDS", (0, 1), (-1, -2), [colors.white, colors.HexColor("#eef2ff")]),
                ("FONTSIZE", (0, 1), (-1, -1), 9),
            ]
        )
    )
    elements.append(t)
    elements.append(Spacer(1, 0.5 * cm))
    elements.append(
        Paragraph(
            f"Inception date: {DSU_INCEPTION} | GST transition: {DSU_GST_TRANSITION}",
            note_style,
        )
    )

    doc.build(elements)
    buffer.seek(0)
    end_date = data["t1_end" if table == "daily" else "t2_end"]
    filename = f"DSU_{table}_{end_date}.pdf"
    return StreamingResponse(
        buffer,
        media_type="application/pdf",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


# ============================================================================
# LeadSquared mirror sync (manual trigger for InsightDesk)
# ============================================================================

@router.post("/lsq-sync")
def trigger_lsq_sync(
    account_id: int = Query(..., description="Account ID to sync"),
    db: Session = Depends(get_db),
    user=Depends(get_current_user_required),
):
    """Manually sync LeadSquared leads for one account into the local mirror.

    InsightDesk reads lead counts from the local mirror. Use this endpoint
    before viewing reports if the mirror is stale (e.g. server was down when
    the scheduled sync ran)."""
    from backend.services.lsq_mirror import sync_account_leads
    result = sync_account_leads(account_id, db=db)
    if "error" in result:
        raise HTTPException(status_code=500, detail=result["error"])
    account = db.query(Account).filter(Account.id == account_id).first()
    log_activity(module="InsightDesk", action="Leads Synced", description=f"LeadSquared leads synced for {account.name if account else 'Client/Brand #'+str(account_id)}: {result.get('synced', result.get('leads', 0))} leads",
                 user_id=getattr(user, "id", None), user_name=getattr(user, "full_name", None) or getattr(user, "email", None),
                 account_id=account_id, account_name=account.name if account else None, db=db)
    return result


# ============================================================================
# DSU Table 3: Lead Attribution Pivot
# ============================================================================

@router.get("/dsu/lead-pivot")
def dsu_lead_pivot(
    start_date: str = Query(..., description="Start date YYYY-MM-DD"),
    end_date: str = Query(..., description="End date YYYY-MM-DD"),
    db: Session = Depends(get_db),
    user=Depends(get_current_user_required),
):
    """DSU Table 3: Lead attribution pivot (Student Source × Student Stage)."""
    return fetch_dsu_lead_pivot(start_date, end_date)


# ============================================================================
# DSU Table 4: Application Submitted and CPA
# ============================================================================

@router.get("/dsu/application-mis")
def dsu_application_mis(
    start_date: Optional[date] = Query(None, description="Start date (default: inception)"),
    end_date: Optional[date] = Query(None, description="End date (default: yesterday in India)"),
    db: Session = Depends(get_db),
    user=Depends(get_current_user_required),
):
    """DSU Table 4: Application Submitted and CPA by Campus/Program."""
    s = start_date.isoformat() if start_date else DSU_INCEPTION
    e = end_date.isoformat() if end_date else dsu_season_spend_end()
    try:
        return fetch_dsu_application_mis(s, e)
    except DsuSeasonSpendUnavailable as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


# ============================================================================
# DSU Table 5: Budget MIS
# ============================================================================

@router.get("/dsu/budget-mis")
def dsu_budget_mis(
    start_date: Optional[date] = Query(None, description="Start date (default: season inception)"),
    end_date: Optional[date] = Query(None, description="End date (default: yesterday in India)"),
    db: Session = Depends(get_db),
    user=Depends(get_current_user_required),
):
    """DSU Table 5: Budget MIS by Campus/Program."""
    s = start_date.isoformat() if start_date else DSU_SEASON_START
    e = end_date.isoformat() if end_date else dsu_season_spend_end()
    try:
        return fetch_dsu_budget_mis(s, e, db_session=db)
    except DsuSeasonSpendUnavailable as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


# ============================================================================
# DSU Table 6: Lead Stage Summary
# ============================================================================

@router.get("/dsu/lead-stages")
def dsu_lead_stages(
    start_date: str = Query(..., description="Start date YYYY-MM-DD"),
    end_date: str = Query(..., description="End date YYYY-MM-DD"),
    db: Session = Depends(get_db),
    user=Depends(get_current_user_required),
):
    """DSU Table 6: Lead Stage Summary."""
    return fetch_dsu_lead_stages(start_date, end_date)


# ============================================================================
# DSU Table 7: Monthly Spend Summary and Balance
# ============================================================================

@router.get("/dsu/monthly-summary")
def dsu_monthly_summary(
    db: Session = Depends(get_db),
    user=Depends(get_current_user_required),
):
    """DSU Table 7: Monthly spend summary and balance."""
    try:
        return fetch_dsu_monthly_summary(db_session=db)
    except DsuSeasonSpendUnavailable as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


# --- Budget entry CRUD for Table 7 ---

class BudgetEntryCreate(BaseModel):
    date: str
    amount: float
    invoice: Optional[str] = ""
    campus: Optional[str] = ""


class BudgetEntryUpdate(BaseModel):
    date: Optional[str] = None
    amount: Optional[float] = None
    invoice: Optional[str] = None
    campus: Optional[str] = None


@router.get("/dsu/budget-entries")
def list_dsu_budget_entries(
    db: Session = Depends(get_db),
    user=Depends(get_current_user_required),
):
    """List all DSU budget entries."""
    entries = db.query(DsuBudgetEntry).order_by(DsuBudgetEntry.entry_date).all()
    return [e.to_dict() for e in entries]


@router.post("/dsu/budget-entries")
def create_dsu_budget_entry(
    entry: BudgetEntryCreate,
    db: Session = Depends(get_db),
    user=Depends(get_current_user_required),
):
    """Create a new DSU budget entry."""
    new_entry = DsuBudgetEntry(
        entry_date=entry.date,
        amount=entry.amount,
        invoice=entry.invoice or "",
        campus=entry.campus or "",
    )
    db.add(new_entry)
    db.commit()
    db.refresh(new_entry)
    return new_entry.to_dict()


@router.put("/dsu/budget-entries/{entry_id}")
def update_dsu_budget_entry(
    entry_id: int,
    entry: BudgetEntryUpdate,
    db: Session = Depends(get_db),
    user=Depends(get_current_user_required),
):
    """Update a DSU budget entry."""
    existing = db.query(DsuBudgetEntry).filter(DsuBudgetEntry.id == entry_id).first()
    if not existing:
        raise HTTPException(status_code=404, detail="Budget entry not found")
    if entry.date is not None:
        existing.entry_date = entry.date
    if entry.amount is not None:
        existing.amount = entry.amount
    if entry.invoice is not None:
        existing.invoice = entry.invoice
    if entry.campus is not None:
        existing.campus = entry.campus
    db.commit()
    db.refresh(existing)
    return existing.to_dict()


@router.delete("/dsu/budget-entries/{entry_id}")
def delete_dsu_budget_entry(
    entry_id: int,
    db: Session = Depends(get_db),
    user=Depends(get_current_user_required),
):
    """Delete a DSU budget entry."""
    existing = db.query(DsuBudgetEntry).filter(DsuBudgetEntry.id == entry_id).first()
    if not existing:
        raise HTTPException(status_code=404, detail="Budget entry not found")
    db.delete(existing)
    db.commit()
    return {"deleted": True, "id": entry_id}
