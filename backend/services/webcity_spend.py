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
    # Inputs B9 and other monthly targets repeat the first of each month.
    first = {'Inputs': 30, 'PPC MIS': 11}.get(sheet.title, 1)
    for i, (value,) in enumerate(sheet.iter_rows(min_col=2, max_col=2,
            min_row=first, values_only=True), first):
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


def reconcile_inputs(raw, amounts_by_platform, through):
    """Reconcile verified dates in the last 15 closed days in a single workbook edit."""
    book = load_workbook(io.BytesIO(raw), read_only=True)
    try:
        inputs = book['Inputs']
        changes = {}
        for platform, amounts in amounts_by_platform.items():
            col, header = {'meta': ('C', 'Meta spend (₹)'), 'google': ('E', 'Google spend (₹)')}[platform]
            if inputs[f'{col}29'].value != header:
                raise ValueError(f'Unexpected Inputs {platform} header')
            for day, amount in amounts.items():
                if not through - timedelta(days=14) <= day <= through:
                    raise ValueError('Spend date outside reconciliation window')
                if not amount.is_finite() or amount < 0 or amount != amount.quantize(Decimal('.01')):
                    raise ValueError('Invalid verified spend')
                address = f'{col}{locate(inputs, day)}'
                prior = inputs[address].value
                if prior is not None and type(prior) not in (float, int):
                    raise ValueError(f'Inputs {address} contains nonnumeric data')
                if prior is None or Decimal(str(prior)) != amount:
                    changes[address.encode()] = format(amount, 'f').encode()
        path = inputs._worksheet_path
    finally:
        book.close()
    if not changes:
        return raw

    output = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(raw)) as source, zipfile.ZipFile(output, 'w') as target:
        for entry in source.infolist():
            contents = source.read(entry)
            if entry.filename == path:
                for address, value in changes.items():
                    pattern = rb'<c\b(?=[^>]*\br="' + address + rb'")([^>]*?)(?:/>|>\s*(?:<v>[^<]*</v>)?\s*</c>)'
                    contents, count = re.subn(
                        pattern, lambda match: b'<c' + match[1] + b'><v>' + value + b'</v></c>', contents
                    )
                    if count != 1:
                        raise ValueError(f'Could not reconcile Inputs {address.decode()}')
            target.writestr(entry, contents)
    return output.getvalue()


def update_file(session, transform, *, original_report=False):
    base = 'https://www.googleapis.com/drive/v3/files/'+TARGET
    def read():
        r = session.get(base+'?alt=media&supportsAllDrives=true',timeout=35)
        r.raise_for_status()
        return r
    file = read()
    output = transform(file.content)
    tag = file.headers.get('ETag')
    if original_report:
        # Drive v2 exposes the file revision ETag in metadata even when
        # the v3 media download supplies no usable version header.
        import hashlib
        base2 = base.replace('/drive/v3/', '/drive/v2/')
        meta = session.get(base2, params={'supportsAllDrives':'true',
            'fields':'id,etag,md5Checksum,editable,mimeType'}, timeout=30)
        meta.raise_for_status()
        info = meta.json()
        if info.get('id') != TARGET or info.get('mimeType') != 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet':
            raise ValueError('Cannot verify workbook identity')
        if not info.get('editable'):
            raise ValueError('Cannot verify workbook write access: original file is read-only')
        if info.get('md5Checksum') != hashlib.md5(file.content, usedforsecurity=False).hexdigest():
            raise ValueError('Concurrent workbook edit')
        tag = info.get('etag')
    if output == file.content:
        return 'already matched'
    if not tag or tag.startswith('W/'):
        raise ValueError('Cannot verify workbook version: Drive returned no strong ETag')
    if transform(output) != output:
        raise ValueError('Cannot verify workbook mapping: second pass changed output')
    if read().content != file.content:
        raise ValueError('Concurrent workbook edit')
    upload = base2.replace('/drive/v2/', '/upload/drive/v2/') if original_report else base.replace('/drive/v3/', '/upload/drive/v3/')
    send = session.put if original_report else session.patch
    response = send(upload+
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


class WebcityAccessError(RuntimeError):
    pass


def google_totals(start, end):
    from datetime import date
    from decimal import ROUND_HALF_UP
    from backend.db.database import SessionLocal
    from backend.db.models import Account
    from backend.services.connectors import GoogleAdsConnector
    from backend.services.google_ads import GoogleAdsApiClient
    from backend.services.config import load_config
    from google.oauth2.service_account import Credentials
    from google.api_core.exceptions import PermissionDenied
    from google.ads.googleads.errors import GoogleAdsException
    with SessionLocal() as db:
        account = db.query(Account).filter(Account.google_external_id.in_(
            (GOOGLE_ID, '255-327-1629'))).one_or_none()
        config = load_config()
        api = GoogleAdsConnector(account) if account and account.google_credentials else GoogleAdsApiClient(config)
        if api.is_valid and not os.getenv('MANTRI_GOOGLE_SA_JSON'):
            client = api.client
        else:
            token = config.get('google_developer_token') or config.get('developer_token')
            if not token:
                raise ValueError('Google Ads developer token required')
            from google.ads.googleads.client import GoogleAdsClient
            ads_creds = Credentials.from_service_account_info(
                json.loads(os.environ['MANTRI_GOOGLE_SA_JSON']),
                scopes=['https://www.googleapis.com/auth/adwords'])
            client = GoogleAdsClient(credentials=ads_creds, developer_token=token, use_proto_plus=True)
        query = ("SELECT customer.id, customer.currency_code, customer.time_zone, segments.date, "
                 "metrics.cost_micros FROM customer "
                 f"WHERE segments.date BETWEEN '{start.isoformat()}' AND '{end.isoformat()}'")
        def query_rows(connection):
            return list(connection.get_service('GoogleAdsService').search(customer_id=GOOGLE_ID, query=query, timeout=20))

        try:
            rows = query_rows(client)
        except (PermissionDenied, GoogleAdsException) as exc:
            if not os.getenv('MANTRI_GOOGLE_SA_JSON'):
                raise
            # Only report grant presence for the known Webcity access paths.
            # Never query spend for the manager or any other customer.
            linked = '3517653501'
            chlear = '1582672897'
            grants = None
            try:
                service = client.get_service('CustomerService')
                grants = {r.split('/')[-1] for r in service.list_accessible_customers(timeout=12).resource_names}
            except Exception:
                pass
            paths = [linked]
            if grants and chlear in grants:
                paths.append(chlear)
            for manager in paths:
                managed = GoogleAdsClient(credentials=ads_creds, developer_token=token,
                                          login_customer_id=manager, use_proto_plus=True)
                try:
                    rows = query_rows(managed)
                    break
                except (PermissionDenied, GoogleAdsException):
                    continue
            else:
                if api.is_valid:
                    try:
                        rows = query_rows(api.client)
                    except (PermissionDenied, GoogleAdsException):
                        rows = None
                else:
                    rows = None
                if rows is None:
                    detail = 'grant lookup unavailable' if grants is None else (
                        f'direct={GOOGLE_ID in grants}, linked manager={linked in grants}, '
                        f'CHLEAR={chlear in grants}, any grant={bool(grants)}')
                    expected = 'mantri-sheets@mis-report-dashdoard.iam.gserviceaccount.com'
                    raise WebcityAccessError(
                        f'Webcity access failed: expected identity={ads_creds.service_account_email == expected}, '
                        + detail) from exc
        amounts = {}
        for row in rows:
            day = date.fromisoformat(row.segments.date)
            if (day in amounts or str(row.customer.id) != GOOGLE_ID or row.customer.currency_code != 'INR'
                    or row.customer.time_zone not in ('Asia/Kolkata','Asia/Calcutta')):
                raise ValueError('Unexpected Google Ads spend row')
            amounts[day] = (Decimal(row.metrics.cost_micros) / 1000000).quantize(
                Decimal('.01'), rounding=ROUND_HALF_UP)
        return amounts


def run_google(day):
    from google.auth.transport.requests import AuthorizedSession
    from google.oauth2.service_account import Credentials
    amount = google_totals(day, day)[day]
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


def verified_source_leads(session, day):
    response = session.get(
        f'https://www.googleapis.com/drive/v3/files/{TARGET}?alt=media&supportsAllDrives=true', timeout=35)
    response.raise_for_status()
    workbook = load_workbook(io.BytesIO(response.content), read_only=True, data_only=True)
    try:
        ppc = workbook['PPC MIS']
        if ppc['C6'].value != 'Google Ads' or ppc['F6'].value not in ('Meta CRM', 'Meta Ads'):
            raise ValueError('Unexpected developer PPC MIS headers')
        row = locate(ppc, day)
        counts = {column: ppc[f'{column}{row}'].value for column in ('C','F','I')}
        if any(type(value) not in (int,float) or value < 0 or value != int(value) for value in counts.values()):
            raise ValueError('Developer PPC counts pending')
        if counts['C'] + counts['F'] != counts['I']:
            raise ValueError('Developer PPC counts do not reconcile')
        return {column: int(value) for column,value in counts.items()}
    finally:
        workbook.close()


def original_daily(raw, amounts, day):
    from backend.services.webcity_report import report_day
    if set(amounts) != {'meta'} or set(amounts['meta']) != {day}:
        raise ValueError('Unexpected Inputs date')
    # Do not rewrite historical rows or a developer-owned report layout.
    if report_day(raw, day) != raw:
        raise ValueError('Unexpected PPC Report: developer daily rows missing')
    return reconcile_inputs(raw, amounts, day)


def google_daily(raw, day, amount):
    """Only fill a blank Google input for one closed day in the original file."""
    from backend.services.webcity_report import report_day
    book = load_workbook(io.BytesIO(raw), read_only=True, data_only=False)
    try:
        inputs = book['Inputs']
        cell = 'E' + str(locate(inputs, day))
        prior = inputs[cell].value
        if prior is not None and (type(prior) not in (float, int) or Decimal(str(prior)) != amount):
            raise ValueError('Google input occupied or conflicting')
    finally:
        book.close()
    if report_day(raw, day) != raw:
        raise ValueError('Missing Google report date')
    return reconcile_inputs(raw, {'google': {day: amount}}, day)


def sync_google_daily(session, day):
    totals = google_totals(day, day)
    if set(totals) != {day}:
        raise ValueError('Missing Google account total')
    return update_file(session, lambda raw: google_daily(raw, day, totals[day]), original_report=True)


def refresh_ppc(session, day):
    from backend.services.webcity_recalc import recalculate
    missing = []

    def transform(raw):
        updated, absent = recalculate(raw, day)
        missing[:] = absent
        return updated

    # update_file validates the revision, checks a second calculation is
    # identical, and downloads the actual saved bytes before reporting success.
    state = update_file(session, transform, original_report=True)
    return state, missing


def recheck_ppc():
    """Catch late browser entries and developer refreshes without rerunning ads."""
    from backend.db.database import SessionLocal
    from backend.db.mini_robos_models import RoboAgent, RoboAudit
    from google.auth.transport.requests import AuthorizedSession
    from google.oauth2.service_account import Credentials
    day = datetime.now(IST).date() - timedelta(days=1)
    with SessionLocal() as db:
        if db.query(RoboAgent).filter_by(slug='webcity-meta-spend').one().paused:
            return
    creds = Credentials.from_service_account_info(json.loads(os.environ['MANTRI_GOOGLE_SA_JSON']),
        scopes=['https://www.googleapis.com/auth/drive'])
    with AuthorizedSession(creds) as session:
        state, missing = refresh_ppc(session, day)
    if state == 'updated' or missing:
        with SessionLocal.begin() as db:
            agent = db.query(RoboAgent).filter_by(slug='webcity-meta-spend').one()
            detail = 'missing ' + ', '.join(missing) if missing else '3 PPC tables verified'
            db.add(RoboAudit(agent_id=agent.id, who='Webcity PPC',
                             action=f'{day}: {state}, {detail}', detail={}))


def run_report():
    from datetime import date
    from time import sleep
    from requests.exceptions import ConnectionError, Timeout
    from backend.db.database import SessionLocal
    from backend.db.models import Account
    from backend.db.mini_robos_models import RoboAgent, RoboAudit
    from google.auth.transport.requests import AuthorizedSession
    from google.oauth2.service_account import Credentials

    end = datetime.now(IST).date() - timedelta(days=1)
    start = end
    amounts, results, failures = {}, [], []

    def meta_totals():
        for attempt in range(3):
            try:
                with SessionLocal() as db:
                    account = db.query(Account).filter(Account.meta_external_id.in_((ACCOUNT, 'act_'+ACCOUNT))).one()
                    rows, _ = fetch_meta_insights(account, end, end)
                break
            except (Timeout, ConnectionError):
                if attempt == 2:
                    raise
                sleep(2 ** attempt)
        values = {}
        for row in rows:
            day = date.fromisoformat(row['date_start'])
            if day in values:
                raise ValueError('Duplicate Meta spend date')
            values[day] = Decimal(str(row['spend']))
        return values

    try:
        values = meta_totals()
        if set(values) != {end}:
            raise ValueError('Missing or ambiguous Meta date')
        amounts['meta'] = values
        results.append('Meta verified')
    except Exception as exc:
        failures.append('Meta: ' + type(exc).__name__)

    try:
        creds = Credentials.from_service_account_info(json.loads(os.environ['MANTRI_GOOGLE_SA_JSON']),
            scopes=['https://www.googleapis.com/auth/drive'])
        leads = None
        try:
            with AuthorizedSession(creds) as session:
                leads = verified_source_leads(session, end)
            results.append('Developer lead counts reconciled')
        except Exception as exc:
            failures.append(f'Developer lead counts: {type(exc).__name__}')
        if leads is not None and amounts:
            with AuthorizedSession(creds) as session:
                status = update_file(session, lambda raw: original_daily(raw, amounts, end),
                                     original_report=True)
            results.append('Original Inputs: ' + status + ' / 3 PPC dates checked')
    except Exception as exc:
        reason = str(exc) if isinstance(exc, ValueError) and str(exc).startswith((
            'Inputs:', 'Unexpected Inputs', 'Expected one PPC Report', 'Unexpected PPC Report',
            'Missing historical PPC Report', 'Could not reconcile Inputs',
            'Cannot verify workbook', 'Concurrent workbook edit', 'Saved file verification failed',
        )) else type(exc).__name__
        if getattr(exc, 'response', None) is not None:
            reason += ' HTTP ' + str(exc.response.status_code)
        failures.append(f'Workbook: {reason}')
        logging.getLogger('AdOptima').exception('Webcity workbook update failed')

    # Isolate Ads access failures from the Meta write. Re-read the revision
    # after that write so the conditional upload cannot revert another edit.
    try:
        google_creds = Credentials.from_service_account_info(
            json.loads(os.environ['MANTRI_GOOGLE_SA_JSON']),
            scopes=['https://www.googleapis.com/auth/drive'])
        with AuthorizedSession(google_creds) as session:
            state = sync_google_daily(session, end)
        results.append('Google verified / Inputs E: ' + state)
    except WebcityAccessError:
        failures.append('Google: Webcity read access unavailable')
    except Exception as exc:
        safe = ('Google input occupied or conflicting', 'Missing Google report date',
                'Missing Google account total')
        failures.append('Google: ' + (str(exc) if str(exc) in safe else type(exc).__name__))

    # Always process verified sheet inputs, even if one API was unavailable
    # or a browser entry arrived before this run.
    try:
        report_creds = Credentials.from_service_account_info(
            json.loads(os.environ['MANTRI_GOOGLE_SA_JSON']),
            scopes=['https://www.googleapis.com/auth/drive'])
        with AuthorizedSession(report_creds) as session:
            state, missing = refresh_ppc(session, end)
        if missing:
            failures.append('PPC incomplete: missing ' + ', '.join(missing))
        else:
            results.append('3 PPC tables and totals verified: ' + state)
    except Exception as exc:
        reason = str(exc) if isinstance(exc, ValueError) and str(exc).startswith((
            'Missing PPC', 'Missing or', 'Unexpected PPC', 'Duplicate PPC',
            'Concurrent workbook edit', 'Saved file verification failed',
        )) else type(exc).__name__
        failures.append('PPC refresh: ' + reason)

    action = f'{start} to {end}: ' + ' / '.join(results + failures)
    with SessionLocal.begin() as db:
        agent = db.query(RoboAgent).filter_by(slug='webcity-meta-spend').one()
        db.add(RoboAudit(agent_id=agent.id, who='Webcity spend', action=action, detail={}))
    if failures:
        raise RuntimeError(action)
