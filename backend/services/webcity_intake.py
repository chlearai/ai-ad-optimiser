"""Account-level Meta intake. Never writes to CRM."""
import json
import logging
import os
import re
from datetime import datetime
import requests
from backend.services import mantri_meta_leads as meta

log = logging.getLogger('AdOptima')


def matches(rows, people):
    def phone(value):
        return re.sub(r'^(?:91|0)(?=\d{10}$)', '', re.sub(r'\D', '', str(value or '')))

    def email(value):
        return str(value or '').strip().lower()

    pairs = {(phone(p.get('phone') or p.get('phone_number') or p.get('mobile')),
              email(p.get('email'))) for p in people if not p.get('deleted_at') and not p.get('is_test')}
    if not any(a and b for a,b in pairs):
        raise ValueError('Reporting API lacks contact fields')
    return {i for i,row in rows.items() if i and len(row)>10 and row[10]
            and row[9] in ('', 'No', 'Not verified') and len(phone(row[6]))>=10
            and '@' in email(row[7]) and (phone(row[6]),email(row[7])) in pairs}


def check_people(db, account, sheets, today):
    from backend.db.sakha_models import SakhaClient
    from backend.services.sakha.sync import MANTRI_SLUG, update_budget
    from backend.services.sakha.client import config_for, make_client
    client = db.query(SakhaClient).filter_by(account_id=account.id, slug=MANTRI_SLUG).one()
    config = config_for(client.slug,client.base_url)
    if config.mode != 'live':
        raise ValueError('Live CRM reporting required')
    people, seen, cursor = [], set(), None
    with requests.Session() as session:
        session.trust_env = False
        reader = make_client(config, lambda: update_budget(client.id), session=session,
                             defer_calls=lambda seconds: update_budget(client.id,seconds))
        while True:
            page = reader.page('persons',cursor=cursor)
            people.extend(page['data'])
            cursor = page.get('next_cursor')
            if cursor is None:
                break
            if not cursor or cursor in seen:
                raise ValueError('Invalid CRM pagination')
            seen.add(cursor)
    rows = meta.workbook_rows(sheets,today)[0]
    indexes = matches(rows,people)
    if not indexes:
        return
    if meta.workbook_rows(sheets,today)[0] != rows:
        raise ValueError('Manual edit detected')
    changes = [{'updateCells':{'start':{'sheetId':meta.LEAD_TAB,'rowIndex':i,'columnIndex':9},
                'rows':[{'values':[{'userEnteredValue':{'stringValue':'Yes'}}]}],
                'fields':'userEnteredValue'}} for i in indexes]
    sheets.batchUpdate(spreadsheetId=meta.SPREADSHEET_ID,body={'requests':changes}).execute()
    after = meta.workbook_rows(sheets,today)[0]
    if any(after[i][9:11]!=['Yes',rows[i][10]] for i in indexes):
        raise ValueError('CRM status verification failed')


def reconcile(event=False):
    from sqlalchemy import text
    from backend.db.database import SessionLocal
    from backend.db.models import Account, AppSetting
    from backend.routes.mantri_webcity_mis import sheet_refresh_lock
    now = datetime.now(meta.IST)
    stamp = now.strftime('%d %b %Y %H:%M IST')
    with SessionLocal() as db, sheet_refresh_lock:
        if not db.execute(text('SELECT pg_try_advisory_xact_lock(659767289051926)')).scalar():
            return
        account = db.query(Account).filter(Account.meta_external_id.in_((meta.ACCOUNT,'act_'+meta.ACCOUNT))).one()
        if account.name.strip().casefold() != 'mantri webcity':
            raise ValueError('Wrong account')
        key = f'webcity_sheet_checks_{account.id}'
        step = 'Meta account lead access'
        verified = False
        leads = {}
        added = 0
        try:
            leads = meta.fetch_submissions(meta.lead_token(account),now.date())
            step = 'Google Sheets access'
            if not os.getenv('MANTRI_GOOGLE_SA_JSON') and not account.crm_credentials:
                raise ValueError('Missing Mantri Sheets credentials')
            sheets = meta.sheets_client(account)
            step = 'Workbook validation and sync'
            added,total = meta.sync(sheets,leads,now.date(),[])
            verified = True
            note = f'{total} submissions verified, {added} added. Spend checked separately.'
            log.info('Webcity account sync: %s',note)
        except Exception as exc:
            reason = str(exc) if isinstance(exc,meta.MetaReadError) else type(exc).__name__
            note = f'{step} blocked ({reason}). Meta IDs retrieved: {len(leads)}.'
            log.warning('Webcity account sync: %s',note)
        item = db.query(AppSetting).filter_by(key=key).with_for_update().first() or AppSetting(key=key)
        state = json.loads(item.value or '{}')
        for tab in ('LEADS META','Day Wise','MIS'):
            old = state.get(tab,{})
            saved = verified and (tab!='LEADS META' or added)
            covered = tab=='LEADS META' or (old.get('result')=='Verified' and old.get('through')==str(now.date()-meta.timedelta(days=1)))
            state[tab] = dict(checked=stamp, through=str(now.date()) if verified and tab=='LEADS META' else old.get('through'),
                              updated=stamp if saved else old.get('updated'),
                              result=('Verified' if covered else 'Review') if verified else 'Blocked',
                              note=note)
        item.value = json.dumps(state)
        db.add(item)
        db.commit()
        if not verified:
            return
        if not event and now.minute in (2,32) and db.execute(text('SELECT pg_try_advisory_xact_lock(659767289051926)')).scalar():
            try:
                check_people(db,account,sheets,now.date())
            except Exception as exc:
                log.warning('Webcity CRM read-only check pending (%s)',type(exc).__name__)
