"""Verified, counts-only Mantri Webcity MIS. No unrelated CRM integrations."""
from datetime import date, datetime, timedelta, timezone
from collections import Counter
import json
from threading import Lock
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response
import hmac
import os
from pydantic import AwareDatetime, BaseModel, Field
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from backend.db.database import get_db
from backend.db.models import Account, AppSetting, UserAccountAssignment
from backend.routes.auth import get_current_user_required

router = APIRouter(prefix='/api/mantri-webcity', tags=['Mantri Webcity MIS'])
IST = timezone(timedelta(hours=5, minutes=30))
START = date(2026, 11, 17)
sheet_refresh_lock = Lock()


@router.get('/meta/lead-events')
def verify_lead_events(request: Request):
    params = request.query_params
    secret = os.getenv('MANTRI_META_VERIFY_TOKEN')
    if not secret or params.get('hub.mode') != 'subscribe' or not hmac.compare_digest(
            params.get('hub.verify_token','').encode(), secret.encode()):
        raise HTTPException(403)
    return Response(params.get('hub.challenge',''), media_type='text/plain')


@router.post('/meta/lead-events')
async def lead_events(request: Request, background: BackgroundTasks):
    from backend.services.mantri_meta_leads import PAGE
    from backend.services.webcity_intake import reconcile
    raw = await request.body()
    secret = os.getenv('MANTRI_META_APP_SECRET') or os.getenv('META_APP_SECRET')
    if not secret or not hmac.compare_digest(request.headers.get('x-hub-signature-256','').encode(),
            b'sha256='+hmac.new(secret.encode(),raw,'sha256').hexdigest().encode()):
        raise HTTPException(403)
    payload = json.loads(raw)
    # Use signed events only as wakeups. Read actual records from the verified account.
    if payload.get('object') == 'page' and any(
        str(entry.get('id')) == PAGE and any(c.get('field')=='leadgen' for c in entry.get('changes',[]))
        for entry in payload.get('entry',[])
    ):
        background.add_task(reconcile,event=True)
    return {'ok': True}


class SheetCheck(BaseModel):
    tabs: list[str]
    through: date
    result: str
    updated: bool = False
    note: str = Field(max_length=180)


@router.get('/{account_id}/sheet-status')
def sheet_status(account_id: int, response: Response, db: Session = Depends(get_db),
                 user=Depends(get_current_user_required)):
    access(account_id, db, user)
    response.headers['Cache-Control'] = 'no-store'
    item = db.query(AppSetting).filter_by(key=f'webcity_sheet_checks_{account_id}').first()
    now = datetime.now(IST)
    return dict(rows=json.loads(item.value) if item else {}, admin=user.role in ('admin','superadmin'),
                expected=str(now.date()-timedelta(days=1)), clock=now.strftime('%d %b %H:%M IST'))


@router.post('/{account_id}/sheet-status')
def record_sheet_check(account_id: int, body: SheetCheck, db: Session = Depends(get_db),
                       user=Depends(get_current_user_required)):
    access(account_id, db, user, edit=True)
    now = datetime.now(IST)
    if (not body.tabs or set(body.tabs)-{'MIS','Day Wise','LEADS META','Daily Log','Meta Overview'}
            or body.result not in ('Verified','Review','Blocked') or body.through > now.date()
            or not body.note.strip()):
        raise HTTPException(400,'Check the selected tabs, date and verification summary.')
    key = f'webcity_sheet_checks_{account_id}'
    item = db.query(AppSetting).filter_by(key=key).with_for_update().first()
    rows = json.loads(item.value) if item else {}
    stamp = now.strftime('%d %b %Y %H:%M IST')
    for tab in body.tabs:
        previous = rows.get(tab, {})
        rows[tab] = dict(checked=stamp, through=str(body.through), result=body.result,
                         note=body.note.strip(), updated=stamp if body.updated and body.result!='Blocked'
                         else previous.get('updated'))
    if not item:
        item = AppSetting(key=key)
        db.add(item)
    item.value = json.dumps(rows)
    db.commit()
    return {'saved': True}
# Verified from all Mantri CRM People and distinct Exotel Call SIDs on 22 Nov.
BASELINE = [
    {'date': '2026-11-17', 'inbound': 4, 'outbound': 1, 'leads': 0},
    {'date': '2026-11-18', 'inbound': 0, 'outbound': 1, 'leads': 2},
    {'date': '2026-11-19', 'inbound': 3, 'outbound': 6, 'leads': 0},
    {'date': '2026-11-20', 'inbound': 0, 'outbound': 9, 'leads': 0},
    {'date': '2026-11-21', 'inbound': 0, 'outbound': 9, 'leads': 29},
]
BASELINE_CHECKED = '2026-11-22T14:37:31+00:00'


@router.get('/{account_id}/automation-coverage')
def get_automation_coverage(account_id: int, db: Session = Depends(get_db),
                            user=Depends(get_current_user_required)):
    from backend.services.mantri_automation_coverage import automation_coverage

    access(account_id, db, user)
    return automation_coverage()


class NurtureException(BaseModel):
    category: Literal['never_entered', 'overdue', 'failed']
    lead: str = Field(min_length=1, max_length=160)
    flow: Literal['Generic Nurture', 'Website Thank You']
    detail: str = Field(min_length=1, max_length=300)


class NurtureExceptionSnapshot(BaseModel):
    checked_at: AwareDatetime
    rows: list[NurtureException] = Field(max_length=1500)


@router.get('/{account_id}/nurture-exceptions')
def get_nurture_exceptions(account_id: int, response: Response, db: Session = Depends(get_db),
                           user=Depends(get_current_user_required)):
    access(account_id, db, user)
    response.headers['Cache-Control'] = 'private, no-store'
    item = db.query(AppSetting).filter_by(key=f'mantri-webcity:{account_id}:nurture-exceptions').first()
    return {
        'snapshot': NurtureExceptionSnapshot.model_validate_json(item.value) if item else None,
        'can_import': user.role in ('admin', 'superadmin'),
    }


@router.put('/{account_id}/nurture-exceptions')
def save_nurture_exceptions(account_id: int, body: NurtureExceptionSnapshot,
                            db: Session = Depends(get_db), user=Depends(get_current_user_required)):
    access(account_id, db, user, edit=True)
    if body.checked_at > datetime.now(timezone.utc):
        raise HTTPException(422, 'Check time cannot be in the future.')
    key = f'mantri-webcity:{account_id}:nurture-exceptions'
    item = db.query(AppSetting).filter_by(key=key).with_for_update().first()
    if item and NurtureExceptionSnapshot.model_validate_json(item.value).checked_at > body.checked_at:
        raise HTTPException(409, 'A newer snapshot is already saved.')
    if item is None:
        item = AppSetting(key=key)
        db.add(item)
    item.value = body.model_dump_json()
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, 'Another snapshot was saved at the same time. Reload and retry.') from None
    return {'saved': True}


@router.get('/{account_id}/automation-coverage/export')
def export_automation_coverage(account_id: int, db: Session = Depends(get_db),
                               user=Depends(get_current_user_required)):
    from io import BytesIO
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    report = get_automation_coverage(account_id, db, user)
    book = Workbook()
    sheet = book.active
    sheet.title = 'Automation Coverage'
    sheet.append([f"Mantri Webcity · Sakhaa snapshot checked {report['checked_on']} (IST)"])
    sheet.merge_cells('A1:G1')
    sheet['A1'].font = Font(bold=True)
    sheet.append(['Automation Name', 'Type', 'No of Cards', 'Total Leads', 'Total Entered',
                  'Not Entered', 'Steps reached and outcomes'])
    for cell in sheet[2]:
        cell.font = Font(bold=True, color='FFFFFF')
        cell.fill = PatternFill('solid', fgColor='740F30')
    for flow in report['flows']:
        sheet.append([flow[key] for key in ('name', 'type', 'card_count', 'total_leads',
                                            'total_entered', 'not_entered', 'outcomes')])
        for column in ('A', 'B', 'G'):
            sheet[f'{column}{sheet.max_row}'].alignment = Alignment(wrap_text=True, vertical='top')
    for column, width in zip('ABCDEFG', (58, 35, 16, 16, 16, 16, 85)):
        sheet.column_dimensions[column].width = width
    sheet.freeze_panes = 'B3'
    sheet.auto_filter.ref = f'A2:G{sheet.max_row}'
    sheet.append(['Card counts include every node in the latest saved version, including triggers and exits.'])
    sheet.merge_cells(start_row=sheet.max_row, start_column=1, end_row=sheet.max_row, end_column=7)
    sheet.append(['Blank lead counts are unavailable. Dispatch totals use reported handoffs.'])
    sheet.merge_cells(start_row=sheet.max_row, start_column=1, end_row=sheet.max_row, end_column=7)
    sheet.append(['Type describes the current flow. Outcomes include historical runs.'])
    sheet.merge_cells(start_row=sheet.max_row, start_column=1, end_row=sheet.max_row, end_column=7)

    output = BytesIO()
    book.save(output)
    filename = f"Mantri_Webcity_Automation_Coverage_{report['checked_on']}.xlsx"
    return Response(output.getvalue(),
                    media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                    headers={'Content-Disposition': f'attachment; filename="{filename}"', 'Cache-Control': 'no-store'})


@router.get('/{account_id}/performance')
@router.post('/{account_id}/performance/refresh')
def advertising_performance(account_id: int, daily_start: date | None = None,
                            daily_end: date | None = None, cumulative_start: date | None = None,
                            cumulative_end: date | None = None, request: Request = None,
                            db: Session = Depends(get_db),
                            user=Depends(get_current_user_required)):
    from backend.services.mantri_performance import (
        INCEPTION, build_section, reporting_ranges, fetch_meta_insights,
    )
    refresh = request is not None and request.method == 'POST'
    access(account_id, db, user, edit=refresh)
    today = datetime.now(IST).date()
    try:
        daily, cumulative = reporting_ranges(daily_start, daily_end, cumulative_start, cumulative_end, today=today)
    except ValueError as error:
        raise HTTPException(400, str(error))
    account = db.query(Account).filter_by(id=account_id).first()
    insights, source, message = None, None, ''
    sheet_sync = None
    if refresh and not sheet_refresh_lock.acquire(blocking=False):
        raise HTTPException(409, 'A Mantri Sheet refresh is already running. Try again shortly.')
    try:
        start, end = (INCEPTION, today) if refresh else (min(daily[0], cumulative[0]), max(daily[1], cumulative[1]))
        try:
            insights, source = fetch_meta_insights(account, start, end)
            daily_section = build_section(insights, *daily)
            cumulative_section = build_section(insights, *cumulative)
        except ValueError as error:
            message = str(error)
        except Exception:
            message = 'Meta reporting is unavailable. Check the Webcity Meta connection and retry.'
        if refresh and not message:
            try:
                from backend.services.mantri_sheets import sync_meta_sheet
                sync_meta_sheet(insights, today, account)
                sheet_sync = {'ok': True, 'message': 'MIS and Day Wise synced to Google Sheets.'}
            except Exception:
                sheet_sync = {'ok': False, 'message': 'Google Sheet sync failed. Check the Mantri Sheets connection and editor access.'}
    finally:
        if refresh:
            sheet_refresh_lock.release()
    if message:
        daily_section = build_section(None, *daily)
        cumulative_section = build_section(None, *cumulative)
    return {'daily': daily_section, 'cumulative': cumulative_section,
            'status': 'unavailable' if message else 'live', 'message': message,
            'source': source, 'inception': INCEPTION.isoformat(), 'timezone': 'Asia/Kolkata',
            'sheet_sync': sheet_sync, 'can_sync_sheet': user.role in ('admin', 'superadmin'),
            'generated_at': datetime.now(timezone.utc).isoformat(),
            'lead_basis': 'Meta-reported leads', 'spend_basis': 'Meta base spend, excluding GST',
            'google_status': 'Not included; Meta-only report'}


class FollowUpLead(BaseModel):
    lead: str = Field(min_length=1, max_length=160)
    owner: str = Field(min_length=1, max_length=160)
    source: str = Field(min_length=1, max_length=100)
    created: AwareDatetime
    due: AwareDatetime | None = None
    category: Literal['escalate', 'reconcile', 'missing', 'not_due', 'reviewed']
    evidence: str = Field(min_length=1, max_length=400)


class FollowUpSnapshot(BaseModel):
    checked_at: AwareDatetime
    rows: list[FollowUpLead] = Field(min_length=1, max_length=1500)


def follow_up_setting(account_id, db):
    return db.query(AppSetting).filter_by(key=f'mantri-webcity:{account_id}:manual-follow-up')


@router.get('/{account_id}/manual-follow-up')
def get_manual_follow_up(account_id: int, response: Response, db: Session = Depends(get_db),
                         user=Depends(get_current_user_required)):
    access(account_id, db, user)
    response.headers['Cache-Control'] = 'private, no-store'
    item = follow_up_setting(account_id, db).first()
    return {'snapshot': FollowUpSnapshot.model_validate_json(item.value) if item else None,
            'can_import': user.role in ('admin', 'superadmin')}


@router.put('/{account_id}/manual-follow-up')
def save_manual_follow_up(account_id: int, body: FollowUpSnapshot, db: Session = Depends(get_db),
                          user=Depends(get_current_user_required)):
    access(account_id, db, user, edit=True)
    if body.checked_at > datetime.now(timezone.utc) or any(
        row.created > body.checked_at or
        (row.category in ('escalate', 'reconcile') and (not row.due or row.due >= body.checked_at)) or
        (row.category == 'missing' and row.due is not None) or
        (row.category == 'not_due' and (not row.due or row.due < body.checked_at))
        for row in body.rows
    ):
        raise HTTPException(422, 'Snapshot dates and classifications do not agree.')
    item = follow_up_setting(account_id, db).with_for_update().first()
    if item and FollowUpSnapshot.model_validate_json(item.value).checked_at > body.checked_at:
        raise HTTPException(409, 'A newer snapshot is already saved.')
    if item is None:
        item = AppSetting(key=f'mantri-webcity:{account_id}:manual-follow-up')
        db.add(item)
    item.value = body.model_dump_json()
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, 'Another snapshot was saved at the same time.') from None
    return {'saved': True}


@router.get('/{account_id}/manual-follow-up/export')
def export_manual_follow_up(account_id: int, checked_at: AwareDatetime,
                            group: Literal['all', 'escalate', 'reconcile', 'missing', 'not_due', 'reviewed'] = 'all',
                            day: date | None = None, db: Session = Depends(get_db),
                            user=Depends(get_current_user_required)):
    from io import BytesIO
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill

    access(account_id, db, user)
    item = follow_up_setting(account_id, db).first()
    if not item:
        raise HTTPException(404, 'No manual follow-up snapshot.')
    snapshot = FollowUpSnapshot.model_validate_json(item.value)
    if snapshot.checked_at != checked_at:
        raise HTTPException(409, 'The snapshot changed. Reload before exporting.')
    book = Workbook()
    sheet = book.active
    sheet.title = 'Follow-up leads'
    sheet.append(['Mantri Webcity · 4-hour initial call task'])
    sheet.append(['Snapshot (IST)', snapshot.checked_at.astimezone(IST).strftime('%d %b %Y %H:%M'),
                  'Intake date', day.isoformat() if day else 'All snapshot dates', 'View', group])
    sheet.append(['Lead', 'Owner', 'Source', 'Created (IST)', 'Saved due (IST)', 'Queue', 'CRM evidence and action'])
    labels = {'escalate': 'Escalate to sales lead', 'reconcile': 'Reconcile pending task',
              'missing': 'No matched initial task', 'not_due': 'Initial task not due', 'reviewed': 'Initial task reviewed'}
    for row in snapshot.rows:
        if (group != 'all' and row.category != group) or (day and row.created.astimezone(IST).date() != day):
            continue
        sheet.append([row.lead, row.owner, row.source, row.created.astimezone(IST).strftime('%d %b %Y %H:%M'),
                      row.due.astimezone(IST).strftime('%d %b %Y %H:%M') if row.due else None,
                      labels[row.category], row.evidence])
        for cell in sheet[sheet.max_row]:
            if isinstance(cell.value, str):
                cell.data_type = 's'
    for cell in sheet[3]:
        cell.font = Font(color='FFFFFF', bold=True)
        cell.fill = PatternFill('solid', fgColor='163C36')
    for column, width in zip('ABCDEFG', (26, 24, 20, 23, 23, 27, 95)):
        sheet.column_dimensions[column].width = width
    sheet.freeze_panes = 'B4'
    sheet.auto_filter.ref = f'A3:G{sheet.max_row}'
    output = BytesIO()
    book.save(output)
    return Response(output.getvalue(), media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                    headers={'Cache-Control': 'private, no-store',
                             'Content-Disposition': 'attachment; filename="Mantri_Webcity_Follow_Up.xlsx"'})


@router.get('/{account_id}/follow-up')
def follow_up(account_id: int, response: Response, db: Session = Depends(get_db),
              user=Depends(get_current_user_required)):
    from backend.db.sakha_models import SakhaClient
    from backend.services.sakha.client import as_utc, config_for
    from backend.services.sakha.follow_up import build_follow_up
    from backend.services.sakha.sync import MANTRI_SLUG, read_snapshot

    access(account_id, db, user)
    response.headers['Cache-Control'] = 'private, no-store'
    client = db.query(SakhaClient).filter_by(account_id=account_id, slug=MANTRI_SLUG).first()
    if not client or config_for(client.slug, client.base_url).mode != 'live':
        return {'status': 'unavailable', 'message': 'Live Sakhaa reporting is unavailable.'}
    as_of = as_utc(client.last_sync_at) if client.last_sync_mode == 'live' else None
    if not as_of:
        return {'status': 'unavailable', 'message': 'Waiting for a successful Sakhaa sync.'}
    keys = ('pipelines', 'users', 'persons', 'deals', 'deal-stage-events', 'activities')
    snapshot = read_snapshot(db, client.id, 'live', keys)
    return {'status': 'available', 'last_sync_failed': client.last_sync_ok is False,
            **build_follow_up(snapshot, as_of, client.stage_map or {}, client.targets or {})}


@router.get('/{account_id}/lead-ageing')
def lead_ageing(account_id: int, response: Response, db: Session = Depends(get_db),
                user=Depends(get_current_user_required)):
    from backend.db.sakha_models import SakhaClient
    from backend.services.sakha.ageing import AGEING_RECORDS, build_lead_ageing
    from backend.services.sakha.client import as_utc, config_for, iso
    from backend.services.sakha.sync import MANTRI_SLUG, read_snapshot

    access(account_id, db, user)
    response.headers['Cache-Control'] = 'no-store'
    client = db.query(SakhaClient).filter_by(account_id=account_id, slug=MANTRI_SLUG).first()
    if not client or config_for(client.slug, client.base_url).mode != 'live':
        return {'status': 'unavailable', 'message': 'Live Sakhaa reporting is not connected for Mantri Webcity.'}

    as_of = as_utc(client.last_sync_at) if client.last_sync_mode == 'live' else None
    if as_of is None:
        return {'status': 'unavailable', 'message': 'Waiting for the first successful Sakhaa sync.'}

    snapshot = read_snapshot(db, client.id, 'live', AGEING_RECORDS)
    stale = (datetime.now(timezone.utc) - as_of >= timedelta(minutes=30)
             or (client.sync_attempt_mode == 'live' and client.last_sync_ok is False))
    return {**build_lead_ageing(snapshot, as_of), 'status': 'stale' if stale else 'live',
            'as_of': iso(as_of)}


@router.post('/{account_id}/refresh-crm')
def refresh_crm(account_id: int, db: Session = Depends(get_db),
                user=Depends(get_current_user_required)):
    from backend.db.sakha_models import SakhaClient
    from backend.services.sakha.client import config_for
    from backend.services.sakha.sync import MANTRI_SLUG, sync_client

    access(account_id, db, user)
    client = db.query(SakhaClient).filter_by(account_id=account_id, slug=MANTRI_SLUG).first()
    if not client or config_for(client.slug, client.base_url).mode != 'live':
        raise HTTPException(503, 'Live Sakhaa reporting is not connected.')
    client_id = client.id
    db.rollback()
    outcome = sync_client(client_id)
    if outcome in ('busy', 'deferred'):
        raise HTTPException(409, 'Sakhaa sync is busy or deferred. Try again shortly.')
    if outcome != 'ok':
        raise HTTPException(503, 'Sakhaa sync failed. Try again shortly.')
    return {'status': 'synced'}


def access(account_id, db, user, edit=False):
    admin = user.role in ('admin', 'superadmin')
    if not admin and (edit or not user.access_insightdesk or not db.query(
            UserAccountAssignment).filter_by(user_id=user.id, account_id=account_id).first()):
        raise HTTPException(403, 'Not authorized for this account')
    account = db.query(Account).filter_by(id=account_id).first()
    if not account or account.name.strip().casefold() != 'mantri webcity':
        raise HTTPException(404, 'Mantri Webcity account not found')


class VerifiedDay(BaseModel):
    date: date
    inbound: int = Field(ge=0, le=10000000, strict=True)
    outbound: int = Field(ge=0, le=10000000, strict=True)
    leads: int = Field(ge=0, le=10000000, strict=True)
    checked_at: datetime


def build_report(saved, now=None, start=None, end=None):
    yesterday = (now or datetime.now(timezone.utc)).astimezone(IST).date() - timedelta(days=1)
    if (start is None) != (end is None):
        raise HTTPException(400, 'Select both From and To dates')
    start, end = start or START, end or yesterday
    if start < START or end > yesterday or start > end:
        raise HTTPException(400, 'Select a valid completed date range from 17 November 2026')
    known = {r['date']: {**r, 'checked_at': BASELINE_CHECKED} for r in BASELINE}
    known.update(saved)
    rows = []
    day = start
    while day <= end:
        rows.append(known.get(day.isoformat(), {'date': day.isoformat(), 'inbound': None, 'outbound': None, 'leads': None, 'checked_at': None}))
        day += timedelta(days=1)
    verified_rows = [r for r in rows if all(r[key] is not None for key in ('inbound', 'outbound', 'leads'))]
    complete = len(verified_rows) == len(rows)
    totals = {key: sum(r[key] for r in verified_rows) if verified_rows else None for key in ('inbound', 'outbound', 'leads')}
    verified_through = None
    for row in rows:
        if not row['checked_at']:
            break
        verified_through = row['date']
    return {'rows': rows, 'totals': totals, 'start': start.isoformat(), 'end': end.isoformat(),
            'through': yesterday.isoformat(), 'complete': complete, 'pending_days': len(rows) - len(verified_rows),
            'verified_through': verified_through,
            'checked_at': max((r['checked_at'] for r in rows if r['checked_at']), default=None),
            'timezone': 'Asia/Kolkata'}


@router.get('/{account_id}/daily-counts')
def daily_counts(account_id: int, start: date | None = None, end: date | None = None,
                 db: Session = Depends(get_db), user=Depends(get_current_user_required)):
    access(account_id, db, user)
    setting = db.query(AppSetting).filter_by(key=f'mantri-webcity:{account_id}:daily-counts').first()
    saved = json.loads(setting.value) if setting and setting.value else {}
    report = build_report(saved, start=start, end=end)
    return {**report, **daily_source_metrics(account_id, db, report),
            'can_update': user.role in ('admin', 'superadmin')}


def daily_source_metrics(account_id, db, report):
    from backend.db.sakha_models import SakhaClient
    from backend.services.mantri_performance import INCEPTION, build_section, fetch_meta_insights
    from backend.services.sakha.ageing import is_test_person
    from backend.services.sakha.client import as_utc, config_for
    from backend.services.sakha.sync import MANTRI_SLUG, read_snapshot

    client = db.query(SakhaClient).filter_by(account_id=account_id, slug=MANTRI_SLUG).first()
    crm_as_of = None
    if client and client.last_sync_mode == 'live' and config_for(client.slug, client.base_url).mode == 'live':
        crm_as_of = as_utc(client.last_sync_at)
    leads = Counter()
    if crm_as_of:
        people = read_snapshot(db, client.id, 'live', ('persons',))['persons']
        for person in people:
            created_at = as_utc(person.get('created_at'))
            if created_at and not person.get('deleted_at') and not is_test_person(person):
                leads[created_at.astimezone(IST).date().isoformat()] += 1
    spend_by_day, spend_checked_at, spend_error = {}, None, None
    start, end = max(INCEPTION, date.fromisoformat(report['start'])), date.fromisoformat(report['end'])
    if start <= end:
        try:
            account = db.get(Account, account_id)
            insights, _ = fetch_meta_insights(account, start, end)
            for row in report['rows']:
                day = date.fromisoformat(row['date'])
                if day >= start:
                    spend_by_day[row['date']] = build_section(insights, day, day)['total']['meta_spend']
            spend_checked_at = datetime.now(timezone.utc).isoformat()
        except Exception:
            spend_by_day = {}
            spend_error = 'Meta spend is unavailable. Check the Webcity Meta connection and retry.'
    for row in report['rows']:
        row['crm_leads'] = leads[row['date']] if crm_as_of and row['date'] < crm_as_of.astimezone(IST).date().isoformat() else row['leads']
        row['meta_spend'] = spend_by_day.get(row['date'])
    for key in ('crm_leads', 'meta_spend'):
        available = [row[key] for row in report['rows'] if row[key] is not None]
        report['totals'][key] = round(sum(available), 2) if available else None
    return {'crm_synced_at': crm_as_of.isoformat() if crm_as_of else None,
            'spend_checked_at': spend_checked_at, 'spend_error': spend_error}


@router.get('/{account_id}/daily-counts/export')
def export_daily_counts(account_id: int, start: date | None = None, end: date | None = None,
                        db: Session = Depends(get_db), user=Depends(get_current_user_required)):
    from io import BytesIO
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, Side
    from fastapi.responses import StreamingResponse
    report = daily_counts(account_id, start, end, db, user)
    book = Workbook()
    sheet = book.active
    sheet.title = 'Mantri MIS'
    sheet.append(['Date', 'Call', None, 'Leads in CRM', 'Meta Spend (INR)'])
    sheet.append([None, 'Inbound', 'Outbound', None, None])
    for cell_range in ('A1:A2', 'B1:C1', 'D1:D2', 'E1:E2'):
        sheet.merge_cells(cell_range)
    for row in report['rows']:
        sheet.append([date.fromisoformat(row['date']), row['inbound'], row['outbound'], row['crm_leads'], row['meta_spend']])
        sheet.cell(sheet.max_row, 1).number_format = 'DD-MM-YYYY'
    sheet.append(['Available totals', *(report['totals'][key] for key in ('inbound', 'outbound', 'crm_leads', 'meta_spend'))])
    total_row = sheet.max_row
    edge = Side(style='thin', color='999999')
    border = Border(left=edge, right=edge, top=edge, bottom=edge)
    for row in sheet.iter_rows(min_row=1, max_row=total_row, max_col=5):
        for cell in row:
            cell.alignment = Alignment(horizontal='center', vertical='center')
            cell.border = border
            cell.font = Font(name='Arial', size=12, bold=cell.row <= 2 or cell.row == total_row)
        sheet.row_dimensions[row[0].row].height = 25
    for col in ('A','B','C','D','E'):
        sheet.column_dimensions[col].width = 20
    sheet.freeze_panes = 'B3'
    sheet.append(['IST · Verified Exotel calls · CRM People created · Meta spend excluding GST'])
    sheet.merge_cells(start_row=sheet.max_row, start_column=1, end_row=sheet.max_row, end_column=5)
    if not report['complete']:
        sheet.append([f"Verified counts pending for {report['pending_days']} day(s). Totals include available values."])
        sheet.merge_cells(start_row=sheet.max_row, start_column=1, end_row=sheet.max_row, end_column=5)
    output = BytesIO()
    book.save(output)
    output.seek(0)
    filename = f"Mantri_MIS_{report['start']}_to_{report['end']}.xlsx"
    return StreamingResponse(output, media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                             headers={'Content-Disposition': f'attachment; filename="{filename}"', 'Cache-Control': 'no-store'})


@router.put('/{account_id}/daily-counts')
def save_daily_counts(account_id: int, body: VerifiedDay, db: Session = Depends(get_db), user=Depends(get_current_user_required)):
    access(account_id, db, user, edit=True)
    now = datetime.now(timezone.utc)
    today = now.astimezone(IST).date()
    if body.date < START or body.date >= today:
        raise HTTPException(400, 'Use a completed reporting day from 17 November 2026')
    if body.checked_at.tzinfo is None or body.checked_at.astimezone(IST).date() <= body.date:
        raise HTTPException(400, 'Verification must be after the reporting day and include a time zone')
    checked = body.checked_at.astimezone(timezone.utc)
    if checked > now + timedelta(minutes=5):
        raise HTTPException(400, 'Verification time cannot be in the future')
    db.query(Account).filter_by(id=account_id).with_for_update().first()
    key = f'mantri-webcity:{account_id}:daily-counts'
    setting = db.query(AppSetting).filter_by(key=key).first()
    saved = json.loads(setting.value) if setting and setting.value else {}
    previous = saved.get(body.date.isoformat())
    if previous and datetime.fromisoformat(previous['checked_at']) > checked:
        raise HTTPException(409, 'A newer verified count is already saved')
    saved[body.date.isoformat()] = {'date': body.date.isoformat(), 'inbound': body.inbound,
        'outbound': body.outbound, 'leads': body.leads, 'checked_at': checked.isoformat()}
    if setting:
        setting.value = json.dumps(saved)
    else:
        db.add(AppSetting(key=key, value=json.dumps(saved)))
    db.commit()
    return {'saved': True, **build_report(saved)}

class SpendAction(BaseModel):
    action: str
    prompt: str = Field(default='', max_length=3000)


@router.post('/{account_id}/spend-sync')
def spend_sync(account_id: int, body: SpendAction, db: Session = Depends(get_db),
               user=Depends(get_current_user_required)):
    from backend.services import mantri_spend as spend
    access(account_id, db, user, edit=body.action in ('save','run'))
    if body.action not in ('save','run','check','view'):
        raise HTTPException(400,'Unknown action')
    key = f'mantri_spend_{account_id}'
    item = db.query(AppSetting).filter_by(key=key).first()
    state = json.loads(item.value) if item else dict(history=[],runs=[])
    now = datetime.now(IST)
    stamp = now.strftime('%d %b %Y %H:%M IST')
    result = {}
    if body.action == 'save':
        if not body.prompt.strip():
            raise HTTPException(400,'Enter instructions first.')
        state['history'] = [dict(at=stamp,text=body.prompt.strip())]+state['history'][:19]
    if body.action in ('check','run'):
        if not sheet_refresh_lock.acquire(False):
            raise HTTPException(409,'Another update is running. Please check again shortly.')
        try:
            account = db.query(Account).filter_by(id=account_id).first()
            run = body.action == 'run'
            days = max(14,(now.date()-spend.START).days) if run else 14
            result = spend.sync(account,now.date(),run,days)
            unresolved = sum(r['status'] not in ('Matched','Before launch') for r in result['rows'])
            result['rows'] = result['rows'][:14]
            result['message'] = f"{stamp} · {body.action} · {result['updated']} updated · {unresolved} to review"
        except Exception as exc:
            code = getattr(getattr(exc,'response',None),'status_code',None)
            if str(exc) == 'Drive access required':
                code = 'Configure MANTRI_GOOGLE_SA_JSON with access to both files'
            result['message'] = f"{stamp} · {body.action} unverified ({code or type(exc).__name__}). Check Google access and workbook layout before retrying."
        finally:
            sheet_refresh_lock.release()
        if run:
            state['runs'] = [result['message']]+state['runs'][:19]
    if body.action in ('save','run'):
        if not item:
            item = AppSetting(key=key)
            db.add(item)
        item.value = json.dumps(state)
        db.commit()
    return dict(**state, **result, default=spend.DEFAULT, admin=user.role in ('admin','superadmin'))
