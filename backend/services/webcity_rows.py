"""Prepend a day within the reserved PPC MIS table without reserializing other sheets."""
from datetime import datetime, timedelta
from io import BytesIO
from xml.dom.minidom import parseString
from zipfile import ZipFile
import re

from openpyxl import load_workbook
from openpyxl.formula.translate import Translator
from openpyxl.utils.datetime import to_excel


def children(node, name):
    return [x for x in node.childNodes if x.localName == name]


def cells(row):
    return {re.sub(r'\d+$', '', x.getAttribute('r')): x for x in children(row, 'c')}


def replace(cell, kind=None, value=None):
    for node in list(cell.childNodes):
        cell.removeChild(node)
    if cell.hasAttribute('t'):
        cell.removeAttribute('t')
    if kind:
        node = cell.ownerDocument.createElement(kind)
        node.appendChild(cell.ownerDocument.createTextNode(str(value)))
        cell.appendChild(node)


def day_row(raw, today):
    from backend.services.webcity_spend import locate
    book = load_workbook(BytesIO(raw), read_only=True, data_only=True)
    try:
        sheet = book['PPC MIS']
        path = sheet._worksheet_path
        epoch = book.epoch
        dates = [r[0] for r in sheet.iter_rows(min_row=11, min_col=2, max_col=2, values_only=True)]
        if sheet['C6'].value != 'Google Ads' or sheet['F6'].value not in ('Meta CRM','Meta Ads'):
            raise ValueError('Check PPC layout')
        if dates and isinstance(dates[0], datetime) and dates[0].date() == today:
            locate(sheet, today)
            return raw
        yesterday = today - timedelta(days=1)
        if locate(sheet, yesterday) != 11:
            raise ValueError('Check PPC dates')
        if any((v.date() if isinstance(v, datetime) else v) == today for v in dates):
            raise ValueError('Duplicate PPC day')
        source = locate(book['Inputs'], today)
        last = 10
        for date in dates:
            if date is None or date == '':
                break
            last += 1
        if last >= 1000:
            raise ValueError('PPC range full')
    finally:
        book.close()
    output = BytesIO()
    with ZipFile(BytesIO(raw)) as src, ZipFile(output, 'w') as dst:
        for entry in src.infolist():
            data = src.read(entry)
            if entry.filename == path:
                doc = parseString(data)
                grid = doc.getElementsByTagName('sheetData')[0]
                rows = {int(r.getAttribute('r')): r for r in children(grid, 'row')}
                cols = 'BCDEFGHIJKLMN'
                template = cells(rows[11])
                if not all(k in template for k in cols):
                    raise ValueError('Incomplete PPC template')
                if last+1 not in rows:
                    row = doc.createElement('row')
                    row.setAttribute('r', str(last+1))
                    grid.insertBefore(row, next((v for k,v in rows.items() if k > last+1), None))
                    rows[last+1] = row
                if any(c in cols and any(children(x, tag) for tag in ('v','f','is'))
                       for c,x in cells(rows[last+1]).items()):
                    raise ValueError('Occupied PPC boundary')
                for n in range(last, 10, -1):
                    dest = rows[n+1]
                    for k, node in cells(dest).items():
                        if k in cols:
                            dest.removeChild(node)
                    anchor = next((x for k,x in cells(dest).items() if k != 'A'), None)
                    for k, original in cells(rows[n]).items():
                        if k not in cols:
                            continue
                        cell = original.cloneNode(True)
                        addr = k+str(n+1)
                        cell.setAttribute('r', addr)
                        for f in children(cell, 'f'):
                            if f.hasAttribute('t') or not f.firstChild:
                                raise ValueError('Unsupported PPC formula')
                            value = f.firstChild.data
                            if '!' not in value:
                                f.firstChild.data = Translator('='+value, origin=k+str(n)).translate_formula(addr)[1:]
                        dest.insertBefore(cell, anchor)
                replace(template['B'], 'v', int(to_excel(today, epoch)))
                for k in 'CFM':
                    replace(template[k])
                for k, a, b in [('D','E','G'), ('G','C','H')]:
                    x, y = f'Inputs!{a}{source}', f'Inputs!{b}{source}'
                    replace(template[k], 'f', f'IF(COUNT({x}),{x},IF(COUNT({y}),{y},""))')
                for k in 'EHIJKLN':
                    if not children(template[k], 'f'):
                        raise ValueError('Missing PPC formula')
                    for v in children(template[k], 'v'):
                        template[k].removeChild(v)
                data = doc.toxml(encoding='utf-8')
                doc.unlink()
            dst.writestr(entry, data)
    return output.getvalue()
