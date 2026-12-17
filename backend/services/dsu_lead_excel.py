"""Build an in-memory workbook from the selected audit snapshot and verified DSU contacts."""
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from urllib.parse import urlparse

import requests
from fastapi import HTTPException
from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from backend.services import dsu_intelligence as li

COLUMNS = [
    ('name', 'Student name', 28), ('mobile', 'Mobile', 19), ('email', 'Email ID', 35),
    ('program', 'Program', 18), ('course', 'Course', 28), ('source', 'Source', 14),
    ('campaign', 'Campaign', 32), ('created', 'Form submitted · IST', 23),
    ('owner', 'Current owner', 25), ('owners', 'Owner history · IST', 46),
    ('first', 'First outbound · IST', 23), ('delay', 'Response time', 19),
    ('window', 'First attempt window', 24), ('attempts', 'Outbound attempts', 21),
    ('answered', 'Answered outbound', 22), ('inbound', 'Inbound calls', 18),
    ('connected', 'Connected calls', 19), ('missed', 'Missed inbound', 19),
    ('talk', 'Talk time · sec', 19), ('stage', 'LSQ stage', 26),
    ('outcome', 'Latest disposition', 27), ('reason', 'Recorded reason', 36),
    ('remarks', 'Call remarks & notes · IST', 60), ('flags', 'Audit observations', 49),
    ('follow', 'Next follow-up · IST', 24), ('application', 'Application status', 26),
    ('submitted', 'Submitted', 16), ('coverage', 'Data coverage', 36), ('id', 'LSQ ID', 40)
]


def contact(credentials, pid):
    key, secret, base = credentials
    if not (key and secret and base and urlparse(base).scheme == 'https'
            and (urlparse(base).hostname or '').endswith('.leadsquared.com')):
        return None
    try:
        with li._slots:
            response = requests.get(base + '/LeadManagement.svc/Leads.GetById',
                                    headers={'x-LSQ-AccessKey': key, 'x-LSQ-SecretKey': secret},
                                    params={'id': pid}, timeout=(3, 6), allow_redirects=False)
        response.raise_for_status()
        lead = response.json()[0]
        if str(lead.get('ProspectID')).lower() == pid.lower():
            return dict(**li.contact_fields(lead), course=li.clean(lead.get('mx_Application_Course')))
    except (requests.RequestException, IndexError, KeyError, TypeError, ValueError, AttributeError):
        pass
    return None


def export(db, account, rows):
    ids = [r.get('id') for r in rows]
    if (not ids or any(not isinstance(i, str) or not 0 < len(i) <= 80 for i in ids)
            or len(set(ids)) != len(ids)):
        raise HTTPException(400, 'Invalid lead selection.')
    allowed = set()
    for start in range(0, len(ids), 500):
        model = li.LeadSquaredLead
        records = db.query(model).filter(model.account_id == 1,
                                         model.created_on >= li.dsu.DSU_SEASON_START,
                                         model.prospect_id.in_(ids[start:start+500])).all()
        allowed.update(r.prospect_id for r in records if li.paid(r))
    if allowed != set(ids):
        raise HTTPException(403, 'Selection unavailable. Refresh the DSU report.')
    credentials = li._get_lsq_credentials(account)
    with ThreadPoolExecutor(max_workers=3) as pool:
        contacts = list(pool.map(lambda pid: contact(credentials, pid), ids))
    if not all(contacts):
        raise HTTPException(503, 'LSQ could not verify every selected contact. Please retry the export.')
    return workbook([{**row, **person} for row, person in zip(rows, contacts)])


def workbook(rows):
    book = Workbook()
    sheet = book.active
    sheet.title = 'Selected leads'
    sheet.freeze_panes = 'B2'
    sheet.sheet_view.showGridLines = False
    sheet.row_dimensions[1].height = 30
    for col, (_, label, width) in enumerate(COLUMNS, 1):
        sheet.column_dimensions[get_column_letter(col)].width = width
        cell = sheet.cell(1, col, label)
        cell.font = Font(bold=True, color='FFFFFF')
        cell.fill = PatternFill('solid', fgColor='12324A' if col < 11 else '106D70')
        cell.alignment = Alignment(vertical='center')
    for index, record in enumerate(rows, 2):
        sheet.row_dimensions[index].height = 68
        for col, (key, _, _) in enumerate(COLUMNS, 1):
            value = record.get(key)
            cell = sheet.cell(index, col)
            if isinstance(value, str):
                cell.value = ILLEGAL_CHARACTERS_RE.sub('', value)
                cell.data_type = 's'
            elif isinstance(value, (int, float)):
                cell.value = value
            cell.alignment = Alignment(vertical='top', wrap_text=True)
            if key == 'flags' and value:
                cell.fill = PatternFill('solid', fgColor='FFF0CE')
            elif index % 2 == 0:
                cell.fill = PatternFill('solid', fgColor='EFF6FA')
    sheet.auto_filter.ref = sheet.dimensions
    output = BytesIO()
    book.save(output)
    return output.getvalue()
