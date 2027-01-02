"""Refresh the original Webcity XLSX formula caches without reserializing the workbook."""
from datetime import date, datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
from io import BytesIO
import re
from zipfile import ZipFile
from openpyxl import load_workbook
from openpyxl.utils.datetime import to_excel

CENT = Decimal('0.01')


def _number(x):
    if type(x) not in (int, float) or x < 0:
        raise ValueError('Invalid PPC numeric source')
    return Decimal(str(x))


def _date(x):
    return x.date() if isinstance(x, datetime) else x


def _cache(raw, edits):
    if not edits:
        return raw
    out = BytesIO()
    with ZipFile(BytesIO(raw)) as src, ZipFile(out, 'w') as dst:
        for member in src.infolist():
            data = src.read(member)
            if member.filename in edits:
                remaining = edits[member.filename].copy()

                def replace(match):
                    addr = match[2]
                    if addr not in remaining:
                        return match[0]
                    value = remaining.pop(addr)
                    kind = 'str' if isinstance(value, str) else 'n'
                    attrs = re.sub(r'\s+t="[^"]*"', '', match[1])
                    return f'<c{attrs} t="{kind}">{match[3]}<v>{value}</v></c>'

                data = re.sub(r'<c\b([^>]*\br="([A-Z]+\d+)"[^>]*)>(<f\b[^>]*>[^<]*</f>)(?:<v(?:\s*/>|>[^<]*</v>))?</c>',
                              replace, data.decode('utf-8')).encode('utf-8')
                if remaining:
                    raise ValueError('Unsupported PPC formula cell encoding')
            dst.writestr(member, data)
    return out.getvalue()


def recalculate(raw, day):
    """Return updated bytes and missing channels. Validate actual formulas before caching."""
    formulas = load_workbook(BytesIO(raw), read_only=True)
    values = load_workbook(BytesIO(raw), read_only=True, data_only=True)
    edits = {}
    try:
        def grid(name, width):
            ws = formulas[name]
            f = list(ws.iter_rows(max_col=width, values_only=True))
            v = list(values[name].iter_rows(max_col=width, values_only=True))

            def put(row, col, expected, value):
                index = ord(col)-65
                formula = f[row-1][index]
                if isinstance(expected, str):
                    expected = (expected,)
                if formula not in expected:
                    raise ValueError(f'Unexpected PPC formula {name} {col}{row}')
                old = v[row-1][index]
                if value == '' and old in (None, ''):
                    return
                if isinstance(value, str):
                    if value == old:
                        return
                elif isinstance(old, datetime) and to_excel(old, formulas.epoch) == value:
                    return
                elif type(old) in (int, float) and abs(Decimal(str(old))-Decimal(str(value))) < Decimal('0.00000001'):
                    return
                edits.setdefault(ws._worksheet_path, {})[f'{col}{row}'] = value

            return f, v, put

        def dates(rows, start):
            result = {}
            for i, row in enumerate(rows[start-1:], start):
                d = _date(row[1])
                if isinstance(d, date):
                    if d in result:
                        raise ValueError('Duplicate PPC date')
                    result[d] = i
            return result

        inp, _, put_input = grid('Inputs', 8)
        mis, _, put_mis = grid('PPC MIS', 12)
        rep, _, put_report = grid('PPC Report', 5)
        if inp[28][2] != 'Meta spend (₹)' or inp[28][4] != 'Google spend (₹)':
            raise ValueError('Unexpected PPC spend headers')
        inputs, daily = dates(inp, 30), dates(mis, 11)
        missing = []
        metrics = {}
        previous = None
        for label, lead_col, spend_col in [('meta','F','G'), ('google','C','D'), ('blended','I','J')]:
            starts = [i+2 for i, row in enumerate(rep, 1) if str(row[1]).strip().lower() == label]
            if len(starts) != 1:
                raise ValueError('Missing or duplicate PPC table')
            start = starts[0]
            end = next((i for i in range(start, len(rep)+1) if str(rep[i-1][1]).lower() in ('total','sum')), None)
            if not end or end <= start:
                raise ValueError('Missing PPC total')
            days = [_date(row[1]) for row in rep[start-1:end-1]]
            if days != [day-timedelta(days=i) for i in reversed(range(len(days)))] or (
                    previous is not None and days != previous):
                raise ValueError('Missing or inconsistent PPC date')
            previous = days
            leads = spend = paid = 0
            for r, d in enumerate(days, start):
                if d not in daily or d not in inputs:
                    raise ValueError('Missing PPC source date')
                j, k = daily[d], inputs[d]
                if d not in metrics:
                    source = inp[k-1]
                    row = mis[j-1]
                    google, meta = _number(row[2]), _number(row[5])
                    if int(google) != google or int(meta) != meta:
                        raise ValueError('Invalid lead count')
                    amounts = []
                    for channel, col, fallback, dest, cost, count, count_col in (
                            ('Google','E','G','D','E',google,'C'), ('Meta','C','H','G','H',meta,'F')):
                        x = source[ord(col)-65]
                        if x is None:
                            x = source[ord(fallback)-65]
                        amount = '' if x is None else _number(x)
                        if amount == '' and d == day:
                            missing.append(channel)
                        amounts.append(amount)
                        a, b = f'Inputs!{col}{k}', f'Inputs!{fallback}{k}'
                        put_mis(j,dest,f'=IF(COUNT({a}),{a},IF(COUNT({b}),{b},""))',amount)
                        put_mis(j,cost,f'=IF(AND(COUNT({dest}{j})=1,{count_col}{j}>0),{dest}{j}/{count_col}{j},"")',
                                amount/count if amount != '' and count else '')
                    g, m = amounts
                    combined = sum(x for x in amounts if x != '') if amounts != ['', ''] else ''
                    total = google+meta
                    put_input(k,'F',f'=IF(COUNT(C{k},E{k},G{k},H{k})=0,"",IF(COUNT(C{k}),C{k},H{k})+IF(COUNT(E{k}),E{k},G{k}))',combined)
                    if d == day and combined != '' and _date(values['Pipeline']['B5'].value) == day and _date(values['Targets']['C18'].value) <= day:
                        put_input(k,'D',f'=IF(AND(B{k}>=Targets!$C$18,B{k}<=Pipeline!$B$5,COUNT(F{k})),B{k},"")',to_excel(day, formulas.epoch))
                    put_mis(j,'I',(f'=IF(COUNT(C{j},F{j})=2,C{j}+F{j},"")',f'=C{j}+F{j}'),total)
                    both = f'=IF(COUNT(D{j},G{j})=2,D{j}+G{j},"")'
                    if row[9] == both and '' in amounts:
                        combined = ''
                    put_mis(j,'J',(both,f'=IF(COUNT(D{j},G{j}),D{j}+G{j},"")',
                                   f'=IF(COUNT(D{j},G{j}),SUM(D{j},G{j}),"")'),combined)
                    put_mis(j,'K',(f'=IFERROR(IF(I{j}>0,J{j}/I{j},""),"")',f'=IF(AND(COUNT(J{j})=1,I{j}>0),J{j}/I{j},"")'),
                            combined/total if total and combined != '' else '')
                    status = 'Complete' if combined != '' else 'Meta missing' if g != '' else 'Google missing' if m != '' else 'Both missing'
                    put_mis(j,'L',f'=IF(COUNT(J{j}),"Complete",IF(COUNT(D{j}),"Meta missing",IF(COUNT(G{j}),"Google missing","Both missing")))',status)
                    metrics[d] = {'google':(google,g), 'meta':(meta,m), 'blended':(total,combined)}
                n, amount = metrics[d][label]
                ref = f"'PPC MIS'!{spend_col}{j}"
                put_report(r,'C',f"='PPC MIS'!{lead_col}{j}",n)
                put_report(r,'D',f'=IF(ISNUMBER({ref}),{ref},"")',amount)
                put_report(r,'E',f'=IF(OR(C{r}=0,D{r}=""),"",ROUND(D{r}/C{r},2))',
                           (amount/n).quantize(CENT, rounding=ROUND_HALF_UP) if n and amount != '' else '')
                leads += n
                if amount != '' and amount > 0:
                    paid += n
                    spend += amount
            put_report(end,'C',f'=SUM(C{start}:C{end-1})',leads)
            put_report(end,'D',f'=SUM(D{start}:D{end-1})',spend)
            put_report(end,'E',f'=IFERROR(D{end}/SUMIF(D{start}:D{end-1},">0",C{start}:C{end-1}),"")',
                       spend/paid if paid else '')
        return _cache(raw, edits), missing
    finally:
        formulas.close()
        values.close()
