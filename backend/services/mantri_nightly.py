"""Mantri Webcity daily close. No CRM writes."""
import io
import json
import logging
import os
import re
import zipfile
from collections import Counter
from datetime import datetime, timedelta
from decimal import Decimal
from xml.sax.saxutils import escape

from openpyxl import load_workbook
from openpyxl.utils.datetime import to_excel

from backend.services import mantri_meta_leads as meta, mantri_spend
from backend.services.mantri_performance import INCEPTION, IST, fetch_meta_insights

log = logging.getLogger('AdOptima')


def patch_overview(raw, changes):
    book = load_workbook(io.BytesIO(raw), read_only=True)
    try:
        tab = book['Meta Overview']
        path = tab._worksheet_path
        if 'MANTRI WEBCITY' not in str(tab['A1'].value).upper() or tab['C2'].value.strip() != 'Through date':
            raise ValueError('Overview layout changed')
        if isinstance(tab['D2'].value, datetime) and to_excel(tab['D2'].value) > changes['D2']:
            raise ValueError('Overview already newer')
    finally:
        book.close()
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(raw)) as src, zipfile.ZipFile(out, 'w') as dst:
        for part in src.infolist():
            data = src.read(part)
            if part.filename == path:
                for ref, value in changes.items():
                    pattern = rb'<c\b(?=[^>]*\br="'+ref.encode()+rb'")([^>]*?)(?:/>|>.*?</c>)'
                    def replace(match):
                        attrs = re.sub(rb'\s+t="[^"]*"', b'', match[1])
                        if isinstance(value, str):
                            return b'<c'+attrs+b' t="inlineStr"><is><t>'+escape(value).encode()+b'</t></is></c>'
                        return b'<c'+attrs+b'><v>'+str(value).encode()+b'</v></c>'
                    data, n = re.subn(pattern, replace, data, flags=re.S)
                    if n != 1:
                        raise ValueError('Missing Overview cell '+ref)
            dst.writestr(part, data)
    result = out.getvalue()
    book = load_workbook(io.BytesIO(result), read_only=True)
    try:
        for row in book['Meta Overview'].iter_rows(max_row=46, max_col=13):
            for cell in row:
                ref = getattr(cell, 'coordinate', '')
                if ref in changes:
                    value = to_excel(cell.value) if isinstance(cell.value, datetime) else cell.value
                    if value != changes[ref]:
                        raise ValueError('Overview verification failed '+ref)
    finally:
        book.close()
    return result


def visits(db, account, end):
    from backend.db.sakha_models import SakhaClient
    from backend.services.sakha.ageing import AGEING_RECORDS, deal_stages
    from backend.services.sakha.sync import MANTRI_SLUG, sync_client, read_snapshot
    from backend.services.sakha.client import config_for
    client = db.query(SakhaClient).filter_by(account_id=account.id, slug=MANTRI_SLUG).one()
    if config_for(client.slug, client.base_url).mode != 'live' or sync_client(client.id) != 'ok':
        raise ValueError('CRM reporting unavailable')
    snapshot = read_snapshot(db, client.id, 'live', AGEING_RECORDS)
    people = {p['id'] for p in snapshot['persons'] if not p.get('deleted_at') and not p.get('is_test')
              and str(p.get('source')).lower() in ('facebook', 'meta', 'meta_ads')}
    counts = Counter()
    for person, (_, stage, entered) in deal_stages(snapshot).items():
        if person in people and entered:
            day = entered.astimezone(IST).date()
            if max(INCEPTION, end.replace(day=1)) <= day <= end:
                counts[stage] += 1
                counts[stage, day] += 1
    return {key: counts[stage, end] if key.endswith('4') else counts[stage]
            for key, stage in [('J4','Site Visit Completed'), ('M4','Site Visit Scheduled'),
                               ('K41','Site Visit Scheduled'), ('K42','Site Visit Completed')]}


def overview(rows, end, ads, spend, sv):
    start = max(INCEPTION, end.replace(day=1))
    forms = [r for i, r in rows.items() if i and r[0] and str(start) <= r[0][:10] <= str(end)]
    dates = Counter(r[0][:10] for i, r in rows.items() if i and r[0])
    n, daily = len(forms), dates[str(end)]
    changes = dict(zip('F9 H9 I9 J9 K9 L9 M9'.split(),
                       (dates[str(end-timedelta(days=i))] for i in reversed(range(7)))))
    changes.update(sv)
    groups = {14:'instantform', 15:'bengaluru', 16:'retargeting'}
    creatives = {14:'pool', 15:'drone', 16:'carousel', 17:'aerial'}
    results, costs = Counter(), Counter()
    for ad in ads:
        count = next((int(a['value']) for a in ad.get('actions', []) if a['action_type']=='lead'), 0)
        for prefix, field, mapping in [('D','campaign_name',groups), ('K','ad_name',creatives)]:
            idx = next((i for i, label in mapping.items() if label in ad[field].lower()), 18)
            if prefix == 'D' and idx == 18 and (count or Decimal(ad['spend'])):
                raise ValueError('New campaign needs Overview mapping')
            results[prefix+str(idx)] += count
            costs[prefix+str(idx)] += Decimal(ad['spend'])
    if sum(costs['D'+str(i)] for i in groups) != spend:
        raise ValueError('Ad and account spend differ')
    total = sum(results['D'+str(i)] for i in groups)
    for i in groups:
        changes['D'+str(i)] = results['D'+str(i)]
        changes['E'+str(i)] = float(costs['D'+str(i)])
    for i in (*creatives, 18):
        key = 'K'+str(i)
        changes[key] = results[key]
        changes['M'+str(i)] = round(float(costs[key])/results[key], 2) if results[key] else '—'
    for col, refs, labels in [
        (1,'J22 J23 J24',['2 bhk','2.5 bhk','3 bhk']),
        (2,'C22 C23 C24 C25',['up to','1 cr –|1.20 cr to|1.10 cr to','above','1.45 cr to']),
        (3,'C30 C31 C32 C33',['within','3 –','6 –','just']),
        (4,'J30 J31 J32 J33',['this weekend','a weekday','next','call'])]:
        counts = Counter()
        for row in forms:
            text = row[col].lower().replace('_',' ').replace('₹','').replace('-', '–').strip()
            match = next((i for i, pat in enumerate(labels) if re.match(pat, text)), None)
            if match is None:
                raise ValueError('Unmapped preference')
            counts[match] += 1
        changes.update({ref: counts[i] for i, ref in enumerate(refs.split())})
    period = f'{start:%d %b}–{end:%d %b}'
    target = 25*((end-start).days+1)
    changes.update(D2=int(to_excel(end)), C5=n, E2=f'{total} Meta results • {n} forms • See status pending below',
                   A7=f'{end:%d %b}   {daily} / 25 forms', E7=f'{period}   {n} / {target} • {n/target:.1%}',
                   J7=f'Attribution gap   {total-n}', A10=f'{period} • {n} forms • {total} attributed results',
                   A12='01  Meta account • '+period,
                   A45=f"Facebook / Meta • SV target {(3*n+9)//10} • {sv['K41']} scheduled • {sv['K42']} visited",
                   A46=f'{period} • ₹{spend:,.2f} spent • {total} results • {n} forms')
    return changes


def run():
    from sqlalchemy import text
    from backend.db.database import SessionLocal
    from backend.db.models import Account, AppSetting
    from backend.routes.mantri_webcity_mis import sheet_refresh_lock
    now = datetime.now(IST)
    today = now.date()
    end = today - timedelta(days=1)
    stamp = now.strftime('%d %b %Y %H:%M IST')
    with SessionLocal() as db, sheet_refresh_lock:
        if not db.execute(text('SELECT pg_try_advisory_xact_lock(659767289051926)')).scalar():
            return
        account = db.query(Account).filter(Account.meta_external_id.in_((meta.ACCOUNT, 'act_'+meta.ACCOUNT))).one()
        if account.name.strip().casefold() != 'mantri webcity':
            raise ValueError('Wrong account')
        key = f'webcity_sheet_checks_{account.id}'
        item = db.query(AppSetting).filter_by(key=key).first() or AppSetting(key=key)
        state = json.loads(item.value or '{}')
        pending = ['LEADS META','Day Wise','MIS','Daily Log','Meta Overview']

        def record(tab, result, note):
            state[tab] = dict(checked=stamp, through=str(end) if result=='Verified' else state.get(tab,{}).get('through'),
                              updated=stamp if result=='Verified' else state.get(tab,{}).get('updated'),
                              result=result, note=note)
            pending.remove(tab)

        step = 'Meta account'
        failed = []
        try:
            insights, _ = fetch_meta_insights(account, INCEPTION, end)
            amounts = {r['date_start']: Decimal(r['spend']) for r in insights}
            if len(amounts) != len(insights) or str(end) not in amounts:
                raise ValueError('Incomplete account report')
            sheets = meta.sheets_client(account)
            token = os.getenv('MANTRI_META_LEADS_TOKEN') or os.getenv('META_SYSTEM_USER_TOKEN')
            step = 'Instant Forms'
            try:
                if not token:
                    raise ValueError('Missing Meta token')
                submissions = meta.fetch_submissions(token, today)
            except Exception as exc:
                failed.append(step+' '+type(exc).__name__)
                submissions = None
            step = 'Sheets write'
            if submissions is not None:
                meta.sync(sheets, submissions, today, insights)
                record('LEADS META','Verified','Submission IDs checked')
            else:
                from backend.services.mantri_sheets import sync_meta_sheet
                sync_meta_sheet(insights, today, account)
                record('LEADS META','Blocked',failed[-1])
            rows, days, _ = meta.workbook_rows(sheets, today)
            if len(days) != (today-INCEPTION).days+3 or days[-1][0] != 'TOTAL':
                raise ValueError('Unexpected reporting range')
            for i, row in enumerate(days[1:-2]):
                day = str(INCEPTION+timedelta(days=i))
                if len(row)<4 or Decimal(str(row[3])) != amounts.get(day):
                    raise ValueError('Daily amount failed verification')
            mis = sheets.values().get(spreadsheetId=meta.SPREADSHEET_ID, range="'MIS '!D5:F6",
                                      valueRenderOption='UNFORMATTED_VALUE').execute()['values']
            if len(mis)!=2 or any(r[0]!=days[-1][1] or round(r[2],2)!=round(days[-1][3],2) for r in mis):
                raise ValueError('MIS totals differ')
            for tab in ('Day Wise','MIS'):
                record(tab,'Review' if failed else 'Verified','Account spend verified; forms pending' if failed else 'Totals checked')
            step = 'Daily Log'
            outcome = mantri_spend.sync(account,today,True,14)
            if any(r['status'] not in ('Matched','Before launch') for r in outcome['rows']):
                raise ValueError('Daily Log mismatch')
            record('Daily Log','Verified','Facebook spend verified')
            if failed:
                raise ValueError('Forms unavailable')
            step = 'Overview ad breakdown'
            from backend.services.connectors import MetaAdsConnector
            from facebook_business.adobjects.adaccount import AdAccount
            start = max(INCEPTION,end.replace(day=1))
            ads = AdAccount('act_'+meta.ACCOUNT,api=MetaAdsConnector(account).api).get_insights(
                fields=['campaign_name','ad_name','actions','spend'],
                params={'level':'ad','time_range':{'since':str(start),'until':str(end)}})
            spend = sum(v for d,v in amounts.items() if d>=str(start))
            ads = list(ads)
            step = 'Sakhaa reporting'
            sv = visits(db,account,end)
            step = 'Meta Overview'
            changes = overview(rows,end,ads,spend,sv)
            mantri_spend.sync(account,today,True,14,changes)
            record('Meta Overview','Verified','Workbook read back; review pending statuses')
        except Exception as exc:
            failed.append(step+' '+type(exc).__name__+' '+str(getattr(getattr(exc,'response',None),'status_code','')))
            for tab in pending.copy():
                record(tab,'Blocked',failed[-1])
        item.value = json.dumps(state)
        db.add(item)
        db.commit()
        if failed:
            raise RuntimeError('Webcity: '+', '.join(failed))
        log.info('Mantri Webcity five reports verified through %s',end)

