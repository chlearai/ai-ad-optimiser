"""Mantri daily spend. Preserve XLSX parts and patch only verified numeric cells."""
import io
import re
import zipfile
from datetime import date, datetime, timedelta
from decimal import Decimal
from openpyxl import load_workbook
from openpyxl.utils.datetime import from_excel

SOURCE = '12BHH2rGLIyWUUBxslI0M5bKc_Sd8nKGOoYcoMh9gLH8'
TARGET = '1ctcG8CtrXAc9prEdVWPG8OquoH-hUO8Y'
START = date(2026, 12, 4)
DEFAULT = 'Copy daily Amount spent from Day Wise to Facebook rows in Daily Log column Q. Verify each amount.'


def number(value):
    return type(value) in (int, float) and 0 <= value < float('inf')


def reconcile(values, raw, today, days=14):
    if values[0][0] != 'Day' or values[0][3] != 'Amount spent':
        raise ValueError('Check Day Wise headers.')
    source, target = {}, {}
    for row in values[1:]:
        if row and number(row[0]):
            source.setdefault(from_excel(row[0]).date(), []).append(row[3] if len(row)>3 else None)
    book = load_workbook(io.BytesIO(raw), read_only=True)
    try:
        sheet = book['Daily Log']
        path = sheet._worksheet_path
        for i, row in enumerate(sheet.iter_rows(min_row=4, max_col=17, values_only=True), 4):
            if i == 4 and (row[:2] != ('Date','Source') or row[16] != 'Spend (₹)'):
                raise ValueError('Check Daily Log headers.')
            if row[1] == 'Facebook' and isinstance(row[0], date):
                day = row[0].date() if isinstance(row[0], datetime) else row[0]
                target.setdefault(day, []).append((i,row[16]))
    finally:
        book.close()
    rows, changes = [], {}
    for offset in range(1, days+1):
        day = today - timedelta(days=offset)
        src, dst = source.get(day, []), target.get(day, [])
        amount = src[0] if len(src)==1 else None
        idx, old = dst[0] if len(dst)==1 else (None,None)
        if day < START:
            status = 'Before launch'
        elif not number(amount):
            status = 'Check Day Wise'
        elif not idx or (old is not None and not number(old)):
            status = 'Check Facebook row'
        elif amount == old:
            status = 'Matched'
        else:
            status = 'Missing' if old is None else 'Mismatch'
            changes['Q'+str(idx)] = amount
        rows.append(dict(day=str(day), source=amount if number(amount) else None,
                         target=old if number(old) else None, status=status))
    return rows, path, changes


def patch(raw, path, changes):
    result = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(raw)) as src, zipfile.ZipFile(result,'w') as out:
        for entry in src.infolist():
            data = src.read(entry)
            if entry.filename == path:
                for cell, amount in changes.items():
                    if not re.fullmatch('Q[0-9]+',cell) or not number(amount):
                        raise ValueError('Invalid spend cell')
                    pattern = rb'(<c\b(?=[^>]*\br="'+cell.encode()+rb'")[^>]*?)(?:/>|>\s*(?:<v>[^<]*</v>)?\s*</c>)'
                    data, count = re.subn(pattern,lambda m: m[1]+b'><v>'+str(Decimal(str(amount))).encode()+b'</v></c>',data)
                    if count != 1:
                        raise ValueError('Unexpected cell layout')
            out.writestr(entry,data)
    return result.getvalue()


def sync(account, today, run, days, overview=None):
    import os, json
    from google.auth.transport.requests import AuthorizedSession
    from google.oauth2.service_account import Credentials
    from urllib.parse import quote
    raw = os.getenv('MANTRI_GOOGLE_SA_JSON','').strip()
    if raw:
        cred = Credentials.from_service_account_info(json.loads(raw),scopes=[
            'https://www.googleapis.com/auth/drive','https://www.googleapis.com/auth/spreadsheets.readonly'])
    else:
        raise ValueError('Drive access required')
    session = AuthorizedSession(cred)
    def get(url):
        response = session.get(url,timeout=25)
        response.raise_for_status()
        return response
    base = 'https://sheets.googleapis.com/v4/spreadsheets/'+SOURCE
    tabs = get(base+'?fields=sheets(properties(title,sheetId))').json()['sheets']
    if not any(t['properties']=={'title':'Day Wise','sheetId':1050812622} for t in tabs):
        raise ValueError('Unexpected source')
    def read():
        return get(base+'/values/'+quote("'Day Wise'!B3:E")+'?valueRenderOption=UNFORMATTED_VALUE').json()['values']
    drive = 'https://www.googleapis.com/drive/v3/files/'+TARGET+'?alt=media&supportsAllDrives=true'
    values = read()
    file = get(drive)
    rows,path,changes = reconcile(values,file.content,today,days)
    updated = 0
    if run and (changes or overview):
        tag = file.headers.get('ETag')
        if not tag or tag.startswith('W/'):
            raise ValueError('No file version')
        output = patch(file.content,path,changes)
        if overview:
            from backend.services.mantri_nightly import patch_overview
            output = patch_overview(output, overview)
        expected = reconcile(values,output,today,days)
        if expected[2] or read()!=values or get(drive).content != file.content:
            raise ValueError('Report changed')
        response = session.patch(drive.replace('/drive/v3/', '/upload/drive/v3/').replace('alt=media','uploadType=media'),
            data=output,headers={'If-Match':tag,'Content-Type':'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'},timeout=45)
        response.raise_for_status()
        saved = get(drive).content
        rows,_,pending = reconcile(read(),saved,today,days)
        if saved!=output or pending or rows!=expected[0]:
            raise ValueError('Verify saved workbook')
        updated = len(changes)
    return dict(rows=rows,updated=updated)
