"""
DSI course performance report: live data from Google Ads + LeadSquared.
"""
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from backend.db.database import get_db
from backend.db.models import Account, DsiBudgetEntry
from backend.routes.auth import get_current_user_required
from backend.services.dsi_data import (
    _dsi_performance,
    dsi_report_total,
    fetch_dsi_lead_pivot,
    fetch_dsi_application_mis,
    fetch_dsi_budget_mis,
    DSI_INCEPTION,
    DSI_GST_TRANSITION,
)
from pydantic import BaseModel
from typing import Literal, Optional

router = APIRouter(prefix="/api/reports", tags=["reports"])


@router.get("/dsi-performance")
def dsi_performance(
    t1_start: str = Query(None, description="Table 1 start date (YYYY-MM-DD)"),
    t1_end: str = Query(None, description="Table 1 end date (YYYY-MM-DD)"),
    t2_start: str = Query(None, description="Table 2 start date (YYYY-MM-DD)"),
    t2_end: str = Query(None, description="Table 2 end date (YYYY-MM-DD)"),
    db: Session = Depends(get_db),
    user=Depends(get_current_user_required),
):
    """DSI Table 1 & 2: Daily and cumulative course performance."""
    account = db.query(Account).filter(Account.name == "DSI").first()
    if not account:
        raise HTTPException(status_code=404, detail="DSI account not found")

    yesterday = _default_cycle_end()

    t1_start_date = t1_start or yesterday
    t1_end_date = t1_end or yesterday
    t2_start_date = max(t2_start or DSI_INCEPTION, DSI_INCEPTION)
    t2_end_date = t2_end or yesterday

    daily_rows, daily_error = _dsi_performance(t1_start_date, t1_end_date, daily=True)
    cumulative_rows, cumulative_error = _dsi_performance(t2_start_date, t2_end_date)

    def build_total(rows, meta_error):
        total = dsi_report_total(rows, ("leads", "google_leads", "meta_leads"), meta_error=meta_error)
        total["cpl"] = round(total["spend"] / total["leads"]) if total["leads"] and total["spend"] is not None else None
        return total

    daily_total = build_total(daily_rows, daily_error)
    cum_total = build_total(cumulative_rows, cumulative_error)

    return {
        "account": account.to_dict() if account else None,
        "t1_start": t1_start_date,
        "t1_end": t1_end_date,
        "t2_start": t2_start_date,
        "t2_end": t2_end_date,
        "inception_date": DSI_INCEPTION,
        "gst_transition_date": DSI_GST_TRANSITION,
        "gst_note": "Spend values before 19-Jun-2026 are without GST. From 19-Jun-2026 onwards, platform cost is multiplied by 1.18.",
        "daily": {
            "meta_error": daily_error,
            "title": f"Daily {t1_start_date}" + (f" to {t1_end_date}" if t1_start_date != t1_end_date else ""),
            "subtitle": "WITHOUT GST (BASE CAMPAIGN METRICS)" if t1_end_date < DSI_GST_TRANSITION else "WITH GST (18% APPLIED)",
            "rows": daily_rows,
            "total": daily_total,
        },
        "cumulative": {
            "meta_error": cumulative_error,
            "title": f"Cumulative {t2_start_date} to {t2_end_date}",
            "subtitle": "WITHOUT GST (BASE CAMPAIGN METRICS)" if t2_end_date < DSI_GST_TRANSITION else "WITH GST (18% APPLIED)",
            "rows": cumulative_rows,
            "total": cum_total,
        },
    }


@router.get("/dsi/lead-pivot")
def dsi_lead_pivot(
    start_date: str = Query(..., description="Start date YYYY-MM-DD"),
    end_date: str = Query(..., description="End date YYYY-MM-DD"),
    db: Session = Depends(get_db),
    user=Depends(get_current_user_required),
):
    """DSI Table 3: Lead attribution pivot (Course × Student Stage)."""
    return fetch_dsi_lead_pivot(start_date, end_date)


def _default_cycle_end():
    from datetime import datetime, timedelta
    from backend.services.dsu_intelligence import IST

    today = datetime.now(IST).date()
    return today.isoformat() if today.isoformat() == DSI_INCEPTION else (today - timedelta(days=1)).isoformat()


@router.get("/dsi/application-mis")
def dsi_application_mis(
    start_date: str = Query(None, description="Start date (default: inception)"),
    end_date: str = Query(None, description="End date (default: yesterday)"),
    db: Session = Depends(get_db),
    user=Depends(get_current_user_required),
):
    """DSI Table 4: Application Submitted and CPA by Department."""
    s = start_date or DSI_INCEPTION
    e = end_date or _default_cycle_end()
    return fetch_dsi_application_mis(s, e)


@router.get("/dsi/budget-mis")
def dsi_budget_mis(
    start_date: str = Query(None, description="Start date (default: inception)"),
    end_date: str = Query(None, description="End date (default: yesterday)"),
    db: Session = Depends(get_db),
    user=Depends(get_current_user_required),
):
    """DSI Table 5: Budget MIS by Department."""
    s = start_date or DSI_INCEPTION
    e = end_date or _default_cycle_end()
    return fetch_dsi_budget_mis(s, e, db_session=db)


# --- Budget entry CRUD for DSI Table 5 ---

BudgetPlatform = Literal["shared", "google", "meta"]


class DsiBudgetEntryCreate(BaseModel):
    date: str
    amount: float
    invoice: Optional[str] = ""
    section: Optional[str] = ""
    platform: BudgetPlatform = "shared"


class DsiBudgetEntryUpdate(BaseModel):
    date: Optional[str] = None
    amount: Optional[float] = None
    invoice: Optional[str] = None
    section: Optional[str] = None
    platform: Optional[BudgetPlatform] = None


@router.get("/dsi/budget-entries")
def list_dsi_budget_entries(
    db: Session = Depends(get_db),
    user=Depends(get_current_user_required),
):
    """List all DSI budget entries."""
    entries = db.query(DsiBudgetEntry).order_by(DsiBudgetEntry.entry_date).all()
    return [e.to_dict() for e in entries]


@router.post("/dsi/budget-entries")
def create_dsi_budget_entry(
    entry: DsiBudgetEntryCreate,
    db: Session = Depends(get_db),
    user=Depends(get_current_user_required),
):
    """Create a new DSI budget entry."""
    new_entry = DsiBudgetEntry(
        entry_date=entry.date,
        amount=entry.amount,
        invoice=entry.invoice or "",
        section=entry.section or "",
        platform=entry.platform,
    )
    db.add(new_entry)
    db.commit()
    db.refresh(new_entry)
    return new_entry.to_dict()


@router.put("/dsi/budget-entries/{entry_id}")
def update_dsi_budget_entry(
    entry_id: int,
    entry: DsiBudgetEntryUpdate,
    db: Session = Depends(get_db),
    user=Depends(get_current_user_required),
):
    """Update a DSI budget entry."""
    existing = db.query(DsiBudgetEntry).filter(DsiBudgetEntry.id == entry_id).first()
    if not existing:
        raise HTTPException(status_code=404, detail="Budget entry not found")
    if entry.date is not None:
        existing.entry_date = entry.date
    if entry.amount is not None:
        existing.amount = entry.amount
    if entry.invoice is not None:
        existing.invoice = entry.invoice
    if entry.section is not None:
        existing.section = entry.section
    if entry.platform is not None:
        existing.platform = entry.platform
    db.commit()
    db.refresh(existing)
    return existing.to_dict()


@router.delete("/dsi/budget-entries/{entry_id}")
def delete_dsi_budget_entry(
    entry_id: int,
    db: Session = Depends(get_db),
    user=Depends(get_current_user_required),
):
    """Delete a DSI budget entry."""
    existing = db.query(DsiBudgetEntry).filter(DsiBudgetEntry.id == entry_id).first()
    if not existing:
        raise HTTPException(status_code=404, detail="Budget entry not found")
    db.delete(existing)
    db.commit()
    return {"deleted": True, "id": entry_id}