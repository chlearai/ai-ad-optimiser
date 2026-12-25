"""Update the three daily PPC report blocks while leaving adjacent cells in place."""
from datetime import date, datetime
from io import BytesIO
from xml.dom.minidom import parseString
from zipfile import ZipFile

from openpyxl import load_workbook
from openpyxl.utils.datetime import from_excel, to_excel
from backend.services.webcity_rows import cells, children, replace


def report_day(raw, day):
    book = load_workbook(BytesIO(raw), read_only=True, data_only=True)
    try:
        report = book['PPC Report']
        path, epoch = report._worksheet_path, book.epoch
        labels = [r[0] for r in report.iter_rows(min_col=2, max_col=2, values_only=True)]
    finally:
        book.close()
    blocks = []
    for label, metrics in [('meta', 'FGH'), ('google', 'CDE'), ('blended', 'IJK')]:
        starts = [i for i, v in enumerate(labels, 1) if str(v).strip().lower() == label]
        if len(starts) != 1:
            raise ValueError(f'Expected one PPC Report {label} table')
        start = starts[0] + 2
        end = next(i for i in range(start, len(labels)+1) if str(labels[i-1]).strip().lower() in ('sum','total'))
        dates = []
        for value in labels[start-1:end-1]:
            if isinstance(value, datetime):
                value = value.date()
            if isinstance(value, (int, float)) and value >= 40000:
                value = from_excel(value, epoch).date()
            if isinstance(value, str):
                for fmt in ('%d %b %Y','%m/%d/%Y','%Y-%m-%d'):
                    try:
                        value = datetime.strptime(value, fmt).date()
                        break
                    except ValueError:
                        pass
            if not isinstance(value, date):
                raise ValueError(f'Unexpected PPC Report {label} date')
            dates.append(value)
        if dates != sorted(set(dates)) or not dates:
            raise ValueError(f'Unexpected PPC Report {label} date order')
        if day not in dates and day <= dates[-1]:
            raise ValueError(f'Missing historical PPC Report date in {label}')
        blocks.append((start, end, dates, metrics))
    if all(day in dates for _,_,dates,_ in blocks):
        return raw
    out = BytesIO()
    cols = 'BCDE'
    with ZipFile(BytesIO(raw)) as src, ZipFile(out,'w') as dst:
        for entry in src.infolist():
            content = src.read(entry)
            if entry.filename == path:
                doc = parseString(content)
                grid = doc.getElementsByTagName('sheetData')[0]
                row_map = {int(r.getAttribute('r')):r for r in children(grid,'row')}
                last = max(i for i,r in row_map.items() if any(
                    c in cols and (children(x,'v') or children(x,'f') or children(x,'is'))
                    for c,x in cells(r).items()))
                for start,end,dates,metrics in sorted(blocks, reverse=True):
                    if day in dates:
                        continue
                    for n in range(last,end-1,-1):
                        original = row_map.get(n)
                        dest = row_map.get(n+1)
                        if dest is None:
                            dest = doc.createElement('row')
                            dest.setAttribute('r',str(n+1))
                            grid.insertBefore(dest,next((row_map[k] for k in sorted(row_map) if k>n+1),None))
                            row_map[n+1] = dest
                        for c,x in cells(dest).items():
                            if c in cols:
                                dest.removeChild(x)
                        for c,x in cells(original).items() if original else []:
                            if c in cols:
                                new = x.cloneNode(True)
                                new.setAttribute('r',f'{c}{n+1}')
                                dest.insertBefore(new,next((y for k,y in cells(dest).items() if len(k)>1 or k>c),None))
                    last += 1
                    dest = row_map[end]
                    for c,x in cells(dest).items():
                        if c in cols:
                            dest.removeChild(x)
                    for c in cols:
                        new = cells(row_map[end-1])[c].cloneNode(False)
                        new.setAttribute('r',f'{c}{end}')
                        dest.insertBefore(new,next((y for k,y in cells(dest).items() if len(k)>1 or k>c),None))
                offset = 0
                for start,end,dates,metrics in sorted(blocks):
                    start += offset
                    if day not in dates:
                        dates = dates + [day]
                        offset += 1
                    for n,d in enumerate(dates,start):
                        row = cells(row_map[n])
                        replace(row['B'],'v',int(to_excel(d,epoch)))
                        lead = f"INDEX('PPC MIS'!${metrics[0]}$11:${metrics[0]}$1000,MATCH(B{n},'PPC MIS'!$B$11:$B$1000,0))"
                        replace(row['C'],'f',f'IFERROR(IF(COUNT({lead}),{lead},""),"")')
                        fields = {'FGH':'C','CDE':'E','IJK':'CE'}[metrics]
                        refs = [f'INDEX(Inputs!${c}$30:${c}$1000,MATCH(B{n},Inputs!$B$30:$B$1000,0))' for c in fields]
                        replace(row['D'],'f',f'IFERROR(IF(COUNT({",".join(refs)})={len(refs)},SUM({",".join(refs)}),""),"")')
                        replace(row['E'],'f',f'IFERROR(IF(COUNT(C{n}:D{n})=2,D{n}/C{n},""),"")')
                    n = start+len(dates)
                    row = cells(row_map[n])
                    for col in 'CDE':
                        if col not in row:
                            row[col] = cells(row_map[n-1])[col].cloneNode(False)
                            row[col].setAttribute('r', f'{col}{n}')
                            row_map[n].insertBefore(row[col], next(
                                (node for key,node in cells(row_map[n]).items() if len(key)>1 or key>col), None))
                    for col in 'CD':
                        replace(row[col],'f',f'SUM({col}{start}:{col}{n-1})')
                    counts, costs = f'C{start}:C{n-1}', f'D{start}:D{n-1}'
                    replace(row['E'],'f',f'IFERROR(SUMPRODUCT(--ISNUMBER({counts}),{costs})/SUMPRODUCT(--ISNUMBER({costs}),{counts}),"")')
                dimensions = doc.getElementsByTagName('dimension')
                if dimensions:
                    import re
                    ref = dimensions[0].getAttribute('ref')
                    match = re.search(r'\d+$', ref)
                    if match and int(match[0]) < last:
                        dimensions[0].setAttribute('ref', ref[:match.start()] + str(last))
                content = doc.toxml(encoding='utf-8')
                doc.unlink()
            dst.writestr(entry,content)
    return out.getvalue()
