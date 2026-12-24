"""Company accounting views. No legacy writes during reads or setup."""
import calendar
from datetime import date, datetime, timedelta, timezone
from typing import Literal
from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm.exc import StaleDataError

from backend.db.database import get_db
from backend.db.revenueops_models import (
    AuditLog, BillingCompanyAssignment, BillingReceipt, InvoiceIssue, IssuerProfile,
    RevClient, RevInvoice, RevPayment, RevReminder, PaymentMode,
)
from backend.routes.auth import get_current_user_required
from backend.routes.revenueops import list_clients, _generate_invoice_reminders

router = APIRouter(prefix="/api/revenueops/desk", tags=["billing"])
Issuer = Literal["CHLEAR", "Sakha"]


def manager(user):
    return user.role in ("admin", "superadmin")


def operator(user=Depends(get_current_user_required)):
    if not manager(user) and not (user.access_revenueops and user.rev_role in ("admin", "finance")):
        raise HTTPException(403, "Use the classic workspace for your assigned role")
    return user


class Form(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, str_max_length=600)


class Profile(Form):
    name: str = Field(min_length=1, max_length=160)
    address: str = Field(min_length=1)
    tax: str = ""
    bank: str = ""
    contact: str = ""
    prefix: str = Field(pattern=r"^[A-Z0-9][A-Z0-9/-]{0,7}$")
    next_number: int = Field(ge=1, le=99999999)
    version: int = 0


class Line(Form):
    description: str = Field(min_length=1, max_length=180, pattern=r"^[^<>]+$")
    qty: int = Field(ge=1, le=100000)
    paise: int = Field(ge=1, le=10000000000)


class Request(Form):
    request_id: str = Field(pattern=r"^[a-zA-Z0-9-]{20,64}$")
    company: Issuer


class Bill(Request):
    client_id: int
    version: int
    issued: date
    due: date
    period: str = Field(default="", pattern=r"^[^<>]*$", max_length=80)
    buyer: str = Field(min_length=1)
    address: str = ""
    tax: str = ""
    notes: str = Field(default="", pattern=r"^[^<>]*$")
    pricing: Literal["service","company","user"]
    lines: list[Line] = Field(min_length=1, max_length=40)
    tax_bps: int = Field(ge=0, le=10000)
    monthly: bool = False
    renewal_of: int | None = None


class Receipt(Request):
    invoice_id: int
    paise: int = Field(gt=0)
    received: date
    mode: PaymentMode
    reference: str = Field(min_length=1, max_length=120, pattern=r"^[^<>]+$")


def conflict():
    raise HTTPException(409, "Record changed or already saved. Refresh and review before retrying.")


def finish(db, user, action, entity, key):
    db.add(AuditLog(user_id=user.id, action=action, entity_type=entity, entity_id=key))
    try:
        db.commit()
    except (IntegrityError, StaleDataError):
        db.rollback()
        conflict()


def clients(db, user):
    rows = list_clients(db=db, user=user)
    links = {r.client_id:r.company for r in db.query(BillingCompanyAssignment)}
    return {c["id"]:dict(id=c["id"], name=c["client_name"], legal=c.get("brand_name"),
                         tax=c.get("gst_number"), address=c.get("address"), days=c.get("default_due_days"),
                         status=c.get("client_status"), company=links.get(c["id"],"Unassigned"))
            for c in rows}


@router.get("")
def ledger(response: Response, user=Depends(operator), db=Depends(get_db)):
    response.headers["Cache-Control"] = "no-store"
    accounts = clients(db,user)
    profiles = {r.company:dict(**r.details, version=r.version, next_number=r.next_number)
                for r in db.query(IssuerProfile)}
    invoices, payments = [], []
    result = db.query(RevInvoice, InvoiceIssue).outerjoin(
        InvoiceIssue, InvoiceIssue.invoice_id == RevInvoice.id).order_by(RevInvoice.invoice_date.desc(), RevInvoice.id.desc())
    receipts = db.query(RevPayment)
    if not manager(user):
        result = result.filter(RevInvoice.client_id.in_(accounts))
        receipts = receipts.filter(RevPayment.client_id.in_(accounts))
    grouped = {}
    for receipt in receipts:
        grouped.setdefault(receipt.invoice_id, []).append(receipt)
    for inv, issue in result:
        company = issue.company if issue else "Unassigned"
        paid = grouped.get(inv.id, [])
        item = inv.to_dict(paid)
        item.update(company=company, snapshot=issue.snapshot if issue else None)
        invoices.append(item)
        for p in paid:
            payments.append(dict(id=p.id, invoice_id=inv.id, amount=p.amount, day=p.payment_date,
                                 mode=p.payment_mode, reference=p.reference_number, company=company))
    return dict(admin=manager(user), profiles=profiles, clients=list(accounts.values()),
                invoices=invoices, payments=payments)


@router.put("/profiles/{company}")
def configure(company: Issuer, data: Profile, user=Depends(operator), db=Depends(get_db)):
    if not manager(user):
        raise HTTPException(403, "Administrator required")
    row = db.get(IssuerProfile, company, with_for_update=True)
    if (row.version if row else 0) != data.version:
        conflict()
    if row and data.next_number < row.next_number:
        raise HTTPException(422, "Numbering cannot move backwards")
    if db.query(IssuerProfile).filter(IssuerProfile.company != company).first():
        if any(p.details["prefix"] == data.prefix for p in db.query(IssuerProfile)
               if p.company != company):
            raise HTTPException(422, "Use a distinct company prefix")
    row = row or IssuerProfile(company=company)
    row.prefix = data.prefix
    row.details = data.model_dump(exclude={"version","next_number"})
    row.next_number = data.next_number
    db.add(row)
    finish(db,user,"configure_"+company,"issuer",None)
    return {"saved":True}


@router.post("/issue")
def issue_bill(data: Bill, user=Depends(operator), db=Depends(get_db)):
    client = db.get(RevClient,data.client_id,with_for_update=True)
    info = clients(db,user).get(data.client_id)
    if not client or not info or info["company"] not in (data.company,"Both") or info["status"] != "active":
        raise HTTPException(403,"Choose an active client assigned to this company")
    profile = db.get(IssuerProfile,data.company,with_for_update=True)
    if not profile or profile.version != data.version:
        conflict()
    if data.due < data.issued or (data.pricing=="company" and data.lines[0].qty!=1):
        raise HTTPException(422,"Check dates and company quantity")
    if data.company=="CHLEAR" and data.pricing!="service":
        raise HTTPException(422,"Choose service pricing for CHLEAR")
    if data.renewal_of is not None:
        prior = db.get(InvoiceIssue,data.renewal_of)
        if (not prior or prior.company!=data.company or not prior.snapshot.get("monthly")
                or prior.snapshot["client_id"]!=client.id or data.issued.isoformat()<prior.snapshot["next_date"]):
            raise HTTPException(422,"Select a valid renewal date and client")
    base = sum(l.qty*l.paise for l in data.lines)
    tax = (base*data.tax_bps+5000)//10000
    if base+tax > 10**14 or profile.next_number>99999999:
        raise HTTPException(422,"Amount or sequence exceeds supported range")
    number = f"{profile.details['prefix']}{profile.next_number:06d}"
    if db.query(RevInvoice.id).filter_by(invoice_number=number).first():
        raise HTTPException(409,"Invoice number in use. Update the next number in Company settings.")
    snapshot = data.model_dump(mode="json",exclude={"request_id"})
    snapshot.update(seller=profile.details, base=base, tax_amount=tax)
    if data.monthly:
        year, month = data.issued.year + data.issued.month//12, data.issued.month%12+1
        snapshot["next_date"] = date(year,month,min(data.issued.day,calendar.monthrange(year,month)[1])).isoformat()
    inv = RevInvoice(client_id=client.id, business_manager_id=client.business_manager_id,
                     invoice_number=number, invoice_date=data.issued.isoformat(), due_date=data.due.isoformat(),
                     invoice_period=data.period, billing_type="service" if data.pricing=="service" else "sakha_"+data.pricing,
                     base_amount=base/100, gst_amount=tax/100, invoice_amount=(base+tax)/100,
                     outstanding_amount=(base+tax)/100, invoice_status="invoice_raised", payment_status="unpaid",
                     description=data.lines[0].description, remarks=data.notes, source="billing_desk",created_by=user.id)
    db.add(inv)
    profile.next_number += 1
    try:
        db.flush()
        _generate_invoice_reminders(inv,db,commit=False)
    except (IntegrityError,StaleDataError):
        db.rollback()
        conflict()
    db.add(InvoiceIssue(invoice_id=inv.id, company=data.company, snapshot=snapshot,
                        request_id=data.request_id, renewal_of=data.renewal_of))
    finish(db,user,"issue_"+data.company,"invoice",inv.id)
    return {"id":inv.id}


@router.post("/receipts")
def receive(data: Receipt, user=Depends(operator), db=Depends(get_db)):
    inv = db.get(RevInvoice,data.invoice_id,with_for_update=True)
    issue = db.get(InvoiceIssue,data.invoice_id)
    if not issue or issue.company!=data.company or inv.client_id not in clients(db,user):
        raise HTTPException(403,"Invoice outside this ledger")
    today = datetime.now(timezone(timedelta(hours=5,minutes=30))).date()
    if data.received.isoformat()<inv.invoice_date or data.received>today:
        raise HTTPException(422,"Check payment date")
    if any(p.reference_number==data.reference for p in inv.payments):
        conflict()
    paid = sum(round(p.amount*100) for p in inv.payments)+data.paise
    balance = round(inv.invoice_amount*100)-paid
    if balance<0 or inv.invoice_status in ("cancelled","credit_note_issued"):
        raise HTTPException(422,"Check payment amount or invoice status")
    p = RevPayment(invoice_id=inv.id,client_id=inv.client_id,amount=data.paise/100,
                   payment_date=data.received.isoformat(),payment_mode=data.mode.value,
                   reference_number=data.reference,created_by=user.id)
    db.add(p)
    inv.amount_received, inv.outstanding_amount = paid/100,balance/100
    inv.payment_status = inv.invoice_status = "partially_paid" if balance else "paid"
    if not balance:
        inv.overdue_days=0
    for reminder in db.query(RevReminder).filter_by(invoice_id=inv.id,auto_generated=True,reminder_status="open"):
        reminder.due_amount=balance/100
        if not balance:
            reminder.reminder_status="done"
    db.flush()
    db.add(BillingReceipt(payment_id=p.id,request_id=data.request_id))
    finish(db,user,"receive_"+data.company,"payment",p.id)
    return {"id":p.id}
