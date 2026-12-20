"""Yesterday's Webcity Meta spend. No CRM, lead or other report writes."""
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
        if value == day:
            hits.append(i)
    if len(hits) != 1:
        raise ValueError(f'{sheet.title}: expected one row for {day}')
    return hits[0]


def prepare(raw, day, amount):
    if not amount.is_finite() or amount < 0 or amount != amount.quantize(Decimal('.01')):
        raise ValueError('Invalid Meta spend')
    book = load_workbook(io.BytesIO(raw), read_only=True)
    try:
        inputs, ppc = book['Inputs'], book['PPC MIS']
        i, j = locate(inputs, day), locate(ppc, day)
        if ppc['G7'].value != 'Spend' or ppc['F6'].value not in ('Meta CRM', 'Meta Ads'):
            raise ValueError('Check Meta column headers')
        expected = f'=IF(COUNT(INPUTS!C{i}),INPUTS!C{i},IF(COUNT(INPUTS!H{i}),INPUTS!H{i},""))'
        formula = str(ppc[f'G{j}'].value).upper().replace("'", '').replace('$','').replace(' ', '')
        if formula not in (expected, f'=INPUTS!C{i}'):
            raise ValueError('PPC MIS G does not link to the matching Inputs C')
        current = inputs[f'C{i}'].value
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
                cell = f'C{i}'.encode()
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


def sync(session, day, amount):
    base = 'https://www.googleapis.com/drive/v3/files/'+TARGET
    def read():
        r = session.get(base+'?alt=media&supportsAllDrives=true',timeout=35)
        r.raise_for_status()
        return r
    file = read()
    output = prepare(file.content, day, amount)
    if output == file.content:
        return 'already matched'
    tag = file.headers.get('ETag')
    if not tag or tag.startswith('W/') or prepare(output, day, amount) != output:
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


def run():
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
