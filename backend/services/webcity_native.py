"""Write Webcity spend and PPC rows through the native Google Sheets API."""
from datetime import date, datetime, timedelta

NATIVE_ID = '16Ss7IkhfFjoAW3id0rUY-Zb99wx-DwByZoUYC8FRk4k'
EPOCH = date(1899, 12, 30)


def day_serial(value):
    if isinstance(value, (int, float)):
        return value
    for pattern in ('%d %b %Y', '%m/%d/%Y', '%Y-%m-%d'):
        try:
            return (datetime.strptime(str(value), pattern).date()-EPOCH).days
        except ValueError:
            continue
    return None


def update_native(sheets, amounts, through, verified_leads=None):
    meta = sheets.get(spreadsheetId=NATIVE_ID, fields='sheets(properties(sheetId,title))').execute()
    ids = {s['properties']['title']: s['properties']['sheetId'] for s in meta['sheets']}
    ranges = ["Inputs!B29:E", "'PPC Report'!B:E"]
    values = sheets.values().batchGet(
        spreadsheetId=NATIVE_ID, ranges=ranges, valueRenderOption='UNFORMATTED_VALUE'
    ).execute()['valueRanges']
    inputs, report = [item['values'] for item in values]
    if inputs[0][:4] != ['Date', 'Meta spend (₹)', 'In report month', 'Google spend (₹)']:
        raise ValueError('Unexpected native Inputs headers')
    requests = []

    def put(sheet, row, column, values):
        fields = []
        for value in values:
            if isinstance(value, str) and value.startswith('='):
                field = {'formulaValue': value}
            elif isinstance(value, str):
                field = {'stringValue': value}
            else:
                field = {'numberValue': value}
            fields.append({'userEnteredValue': field})
        requests.append({'updateCells': {
            'start': {'sheetId': ids[sheet], 'rowIndex': row-1, 'columnIndex': column-1},
            'rows': [{'values': fields}], 'fields': 'userEnteredValue',
        }})

    for platform, column in [('meta', 3), ('google', 5)]:
        for day, amount in amounts.get(platform, {}).items():
            if not through - timedelta(days=14) <= day <= through or not amount.is_finite() or amount < 0:
                raise ValueError('Invalid native spend row')
            serial = (day-EPOCH).days
            hits = [row for row, cells in enumerate(inputs[1:], 30) if cells and day_serial(cells[0]) == serial]
            if len(hits) != 1:
                raise ValueError(f'Expected one Inputs row for {day}')
            put('Inputs', hits[0], column, [float(amount)])

    serial = (through-EPOCH).days
    for label, lead_col, spend_cols in [('blended','I','CE'), ('google','C','E'), ('meta','F','C')]:
        starts = [i for i, row in enumerate(report, 1) if row and str(row[0]).strip().lower() == label]
        if len(starts) != 1:
            raise ValueError(f'Expected one PPC Report {label} table')
        start = starts[0] + 2
        total = next(i for i in range(start,len(report)+1) if report[i-1]
                     and str(report[i-1][0]).strip().lower() in ('sum','total'))
        rows = [i for i in range(start,total) if report[i-1] and day_serial(report[i-1][0]) == serial]
        if len(rows) > 1:
            raise ValueError(f'Duplicate date in PPC Report {label}')
        row = rows[0] if rows else total
        if not rows:
            previous = day_serial(report[total-2][0])
            if previous is None or previous >= serial:
                raise ValueError(f'Cannot append date to PPC Report {label}')
            area = {'sheetId':ids['PPC Report'], 'startColumnIndex':1, 'endColumnIndex':5,
                    'startRowIndex':row-1, 'endRowIndex':row}
            requests.append({'insertRange':{'range':area,'shiftDimension':'ROWS'}})
            requests.append({'copyPaste':{
                'source':dict(area,startRowIndex=row-2,endRowIndex=row-1), 'destination':area,
                'pasteType':'PASTE_FORMAT',
            }})
            total += 1
        lead = f"INDEX('PPC MIS'!${lead_col}$11:${lead_col}$1000,MATCH(B{row},'PPC MIS'!$B$11:$B$1000,0))"
        spend = ','.join(f'INDEX(Inputs!${col}$30:${col}$1000,MATCH(B{row},Inputs!$B$30:$B$1000,0))'
                         for col in spend_cols)
        lead_formula = f'=IFERROR(IF(COUNT({lead}),{lead},""),"")'
        if verified_leads is not None:
            lead_formula = f'=IFERROR(IF(COUNT({lead}),{lead},{verified_leads[lead_col]}),{verified_leads[lead_col]})'
        put('PPC Report',row,2,[serial, lead_formula,
            f'=IFERROR(IF(COUNT({spend})={len(spend_cols)},SUM({spend}),""),"")',
            f'=IFERROR(IF(COUNT(C{row}:D{row})=2,D{row}/C{row},""),"")'])
        leads, costs = f'C{start}:C{total-1}', f'D{start}:D{total-1}'
        put('PPC Report',total,3,[f'=SUM({leads})',f'=SUM({costs})',
            f'=IFERROR(SUMPRODUCT(--ISNUMBER({leads}),{costs})/SUMPRODUCT(--ISNUMBER({costs}),{leads}),"")'])

    response = sheets.batchUpdate(spreadsheetId=NATIVE_ID, body={'requests':requests}).execute()
    if len(response.get('replies', [])) != len(requests):
        raise ValueError('Native batch response incomplete')
    return f'native batch saved ({len(requests)} operations)'
