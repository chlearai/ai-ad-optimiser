"""Webcity daily PPC date and previous-day spend. No CRM writes."""
import io
import json
import logging
import os
import re
import zipfile
from datetime import datetime, timedelta
from decimal import Decimal

from openpyxl import load_workbook
from backend.services.mantri_performance import IST, fetch_meta_insights
from backend.services.mantri_spend import TARGET

ACCOUNT = '659767289051926'


def locate(sheet, day):
    hits = []
    for i, (value,) in enumerate(sheet.iter_rows(min_col=2, max_col=2,
            min_row=11 if sheet.title == 'PPC MIS' else 1, values_only=True),
            11 if sheet.title == 'PPC MIS' else 1):
        if isinstance(value, datetime):
            value = value.date()
        if isinstance(value, str):
            for fmt in ('%d %b %Y', '%Y-%m-%d'):
                try:
                    value = datetime.strptime(value.strip(), fmt).date()
                    break
                except ValueError:
                    continue
        if value == day:
            hits.append(i)
    if len(hits) != 1:
        raise ValueError(f'{sheet.title}: expected one row for {day}')
    return hits[0]


def prepare(raw, day, amount, google=False):
    col, report, fallback = ('E','D','G') if google else ('C','G','H')
    if not amount.is_finite() or amount < 0 or amount != amount.quantize(Decimal('.01')):
        raise ValueError('Invalid spend')
    book = load_workbook(io.BytesIO(raw), read_only=True)
    try:
        inputs, ppc = book['Inputs'], book['PPC MIS']
        cached = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
        try:
            i = locate(cached['Inputs'], day)
            j = locate(cached['PPC MIS'], day)
        finally:
            cached.close()
        if google and (inputs['E29'].value != 'Google spend (₹)' or ppc['C6'].value != 'Google Ads'):
            raise ValueError('Check Google headers')
        if not google and ppc['F6'].value not in ('Meta CRM','Meta Ads'):
            raise ValueError('Check Meta headers')
        if ppc[report+'7'].value != 'Spend':
            raise ValueError('Check spend column')
        src, alt = f'INPUTS!{col}{i}', f'INPUTS!{fallback}{i}'
        expected = f'=IF(COUNT({src}),{src},IF(COUNT({alt}),{alt},""))'
        formula = str(ppc[f'{report}{j}'].value).upper().replace("'", '').replace('$','').replace(' ', '')
        if formula not in (expected, '='+src):
            raise ValueError('PPC spend link mismatch')
        current = inputs[f'{col}{i}'].value
        if current is not None:
            if type(current) in (float, int) and Decimal(str(current)) == amount:
                return raw
            raise ValueError('Conflicting Inputs spend')
        path = inputs._worksheet_path
    finally:
        book.close()
    buf = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(raw)) as src, zipfile.ZipFile(buf,'w') as dst:
        for entry in src.infolist():
            data = src.read(entry)
            if entry.filename == path:
                cell = f'{col}{i}'.encode()
                pattern = rb'<c\b(?=[^>]*\br="'+cell+rb'")([^>]*?)(?:/>|>\s*(?:<v>\s*</v>)?\s*</c>)'
                def fill(match):
                    attrs = match[1]
                    if re.search(rb'\bt="(?!n")', attrs):
                        raise ValueError('Unexpected cell type')
                    return b'<c'+attrs+b'><v>'+format(amount,'f').encode()+b'</v></c>'
                data, count = re.subn(pattern, fill, data)
                if count != 1:
                    raise ValueError('Expected one formatted empty Inputs cell')
            dst.writestr(entry,data)
    return buf.getvalue()


def sync(session, day, amount, google=False):
    return update_file(session, lambda raw: prepare(raw, day, amount, google))


def update_file(session, transform):
    base = 'https://www.googleapis.com/drive/v3/files/'+TARGET
    def read():
        r = session.get(base+'?alt=media&supportsAllDrives=true',timeout=35)
        r.raise_for_status()
        return r
    file = read()
    output = transform(file.content)
    if output == file.content:
        return 'already matched'
    tag = file.headers.get('ETag')
    if not tag or tag.startswith('W/') or transform(output) != output:
        raise ValueError('Cannot verify workbook version or mapping')
    if read().content != file.content:
        raise ValueError('Concurrent workbook edit')
    response = session.patch(base.replace('/drive/v3/', '/upload/drive/v3/')+
        '?uploadType=media&supportsAllDrives=true', data=output, timeout=45,
        headers={'If-Match':tag,'Content-Type':'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'})
    response.raise_for_status()
    if read().content != output:
        raise ValueError('Saved file verification failed')
    return 'updated'


def ensure_today(today):
    from backend.services.webcity_rows import day_row
    from google.auth.transport.requests import AuthorizedSession
    from google.oauth2.service_account import Credentials
    creds = Credentials.from_service_account_info(json.loads(os.environ['MANTRI_GOOGLE_SA_JSON']),
        scopes=['https://www.googleapis.com/auth/drive'])
    with AuthorizedSession(creds) as session:
        return update_file(session, lambda raw: day_row(raw, today))


def run_meta():
    from backend.db.database import SessionLocal
    from backend.db.models import Account
    from google.auth.transport.requests import AuthorizedSession
    from google.oauth2.service_account import Credentials
    day = datetime.now(IST).date() - timedelta(days=1)
    with SessionLocal() as db:
        account = db.query(Account).filter(Account.meta_external_id.in_((ACCOUNT,'act_'+ACCOUNT))).one()
        rows, _ = fetch_meta_insights(account, day, day)
    if len(rows) != 1 or rows[0]['date_start'] != day.isoformat():
        raise ValueError('Missing or ambiguous Meta report')
    amount = Decimal(str(rows[0]['spend']))
    creds = Credentials.from_service_account_info(json.loads(os.environ['MANTRI_GOOGLE_SA_JSON']),
        scopes=['https://www.googleapis.com/auth/drive'])
    with AuthorizedSession(creds) as session:
        result = sync(session, day, amount)
    logging.getLogger('AdOptima').info('Webcity %s INR %s %s', day, amount, result)


GOOGLE_ID = '2553271629'


def cost(client, day):
    from decimal import ROUND_HALF_UP
    service = client.get_service('GoogleAdsService')
    query = ("SELECT customer.id, customer.currency_code, customer.time_zone, metrics.cost_micros "
             f"FROM customer WHERE segments.date = '{day.isoformat()}'")
    rows = list(service.search(customer_id=GOOGLE_ID, query=query))
    if len(rows) != 1:
        raise ValueError('Missing Google account total')
    row = rows[0]
    if (str(row.customer.id) != GOOGLE_ID or row.customer.currency_code != 'INR'
            or row.customer.time_zone not in ('Asia/Kolkata','Asia/Calcutta')):
        raise ValueError('Check customer, currency or timezone')
    return (Decimal(row.metrics.cost_micros)/1000000).quantize(Decimal('.01'), rounding=ROUND_HALF_UP)


def run_google(day):
    from backend.db.database import SessionLocal
    from backend.db.models import Account
    from backend.services.connectors import GoogleAdsConnector
    from backend.services.google_ads import GoogleAdsApiClient
    from backend.services.config import load_config
    from google.auth.transport.requests import AuthorizedSession
    from google.oauth2.service_account import Credentials
    with SessionLocal() as db:
        account = db.query(Account).filter(Account.google_external_id.in_(
            (GOOGLE_ID, '255-327-1629'))).one_or_none()
        config = load_config()
        api = GoogleAdsConnector(account) if account and account.google_credentials else GoogleAdsApiClient(config)
        if api.is_valid:
            amount = cost(api.client, day)
        else:
            token = config.get('google_developer_token') or config.get('developer_token')
            if not token:
                raise ValueError('Google Ads developer token required')
            from google.ads.googleads.client import GoogleAdsClient
            ads_creds = Credentials.from_service_account_info(
                json.loads(os.environ['MANTRI_GOOGLE_SA_JSON']),
                scopes=['https://www.googleapis.com/auth/adwords'])
            amount = cost(GoogleAdsClient(credentials=ads_creds, developer_token=token,
                                          use_proto_plus=True), day)
    creds = Credentials.from_service_account_info(json.loads(os.environ['MANTRI_GOOGLE_SA_JSON']),
        scopes=['https://www.googleapis.com/auth/drive'])
    with AuthorizedSession(creds) as session:
        state = sync(session, day, amount, google=True)
    return f'Google Ads {day} INR {amount} {state}'


def run():
    from backend.db.database import SessionLocal
    from backend.db.mini_robos_models import RoboAgent, RoboAudit
    day = datetime.now(IST).date() - timedelta(days=1)
    errors = []
    today = day + timedelta(days=1)
    try:
        row_status = f'PPC {today} ' + ensure_today(today)
    except Exception as exc:
        row_status = 'PPC date failed: ' + type(exc).__name__
        errors.append(row_status)
    try:
        run_meta()
        meta = 'Meta verified'
    except Exception as exc:
        reason = str(exc) if isinstance(exc, ValueError) and str(exc).startswith((
            'Inputs: expected','PPC MIS: expected','Check Meta','PPC spend link',
            'Conflicting Inputs','Missing or ambiguous','Check spend','Invalid spend',
            'Expected one formatted','Cannot verify workbook','Unexpected cell type'
        )) else type(exc).__name__
        meta = 'Meta failed: '+reason
        errors.append(meta)
    try:
        google = run_google(day)
    except Exception as exc:
        reason = str(exc) if type(exc) is ValueError and str(exc) in (
            'Google Ads developer token required','Missing Google account total',
            'Check Google headers','PPC spend link mismatch','Conflicting Inputs spend',
            'Expected one formatted empty Inputs cell','Check customer, currency or timezone'
        ) else type(exc).__name__
        if type(exc).__name__ == 'GoogleAdsException':
            failures = getattr(getattr(exc, 'failure', None), 'errors', [])
            if failures:
                code = str(failures[0].error_code).strip()
                if re.fullmatch(r'[a-z_]+: [A-Z_0-9]+', code):
                    reason = code
        google = 'Google Ads failed: '+reason
        errors.append(google)
    with SessionLocal.begin() as db:
        agent = db.query(RoboAgent).filter_by(slug='webcity-meta-spend').one()
        db.add(RoboAudit(agent_id=agent.id, who='Webcity spend', action=row_status+' / '+meta+' / '+google, detail={}))
    if errors:
        raise RuntimeError(', '.join(errors))
