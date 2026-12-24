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


# Public reports have a fixed six-column identity block. Only the detailed
# workbook includes internal identifiers and the full ownership trail.
COMMON = 'serial name mobile email course created'
LAYOUTS = {
    'all': 'source campaign owner delay attempts connected missed stage reason latestNote application flags',
    'source': 'source campaign',
    'timing': 'owner first delay window stage',
    'stage': 'owner previous stage changed attempts connected latestNote',
    'reason': 'source owner delay attempts connected talk reason junkNote junkDate flags',
    'connection': 'owner attempts answered unanswered inbound missed talk lastCall stage',
    'application': 'source campaign owner application submittedDate days attempts connected',
}
AUDITS = {
    'submitted': 'source application submittedDate days',
    'timely': 'first delay firstStatus',
    'connected': 'connected talk lastConnected',
    'notes': 'feedbackDate author disposition note',
    'junk': 'attempts connected talk reason junkNote flags',
    'overdue': 'lastConnected follow overdue latestNote',
    'late': 'first delay stage',
    'mismatch': 'callDate callStatus disposition duration note mismatch',
    'unsupported': 'attempts connected talk reason junkDate junkNote',
    'missed': 'missedDate missed callback wait stage',
    'waiting': 'missedDate missed elapsed stage',
    'delayed': 'missedDate callback wait stage',
    'interest': 'interestDate interestNote junkDate reason latestNote',
    'parent': 'connected talk objection note stage',
    'short': 'callDate duration shortCount disposition note',
    'unmatched': 'callDate duration availability stage',
    'ncx': 'callDate duration transcript disposition note',
    'missing': 'junkDate attempts connected talk availability',
    'unknown': 'stage eventCount issues lastEvent',
    'recovery': 'stage application lastConnected follow latestNote',
}
LAYOUTS.update({'audit-' + k: 'owner ' + v for k, v in AUDITS.items()})
LABELS = dict((key, label) for key, label, _ in COLUMNS)
LABELS.update(
    serial='Sl No.', name='Student name', created='Lead created · IST', course='Course',
    first='First outbound call · IST', delay='Time to first attempt', window='First attempt status',
    previous='Previous stage', changed='Stage changed · IST', latestNote='Latest call remarks',
    junkNote='LSQ call remarks', junkDate='Marked Junk · IST', talk='Talk time · HH:MM:SS',
    unanswered='Unanswered outbound', lastCall='Last call · IST', submittedDate='Application submitted · IST',
    days='Days to convert', firstStatus='First call status', lastConnected='Last connected · IST',
    feedbackDate='Feedback date · IST', author='Feedback author', disposition='Recorded disposition',
    note='LSQ remarks', overdue='Overdue duration', callDate='Call date · IST', callStatus='Actual call status',
    duration='Call duration · HH:MM:SS', mismatch='Mismatch observation', missedDate='Missed call · IST',
    callback='Next outbound attempt · IST', wait='Callback delay', elapsed='Time since missed call',
    interestDate='Interest recorded · IST', interestNote='Interest remarks', objection='Parent objection',
    shortCount='Short calls', availability='Feedback availability', transcript='Available transcript',
    eventCount='Available activities', issues='Missing information', lastEvent='Last activity · IST',
)


def columns(layout):
    if layout == 'detailed':
        return COLUMNS
    if layout not in LAYOUTS:
        raise HTTPException(400, 'Unknown DSU report format.')
    return [(key, LABELS[key], 12 if key == 'serial' else len(LABELS[key]) + 6)
            for key in (COMMON + ' ' + LAYOUTS[layout]).split()]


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


def export(db, account, rows, layout='detailed'):
    columns(layout)
    ids = [r.get('id') for r in rows]
    if (not ids or any(not isinstance(i, str) or not 0 < len(i) <= 80 for i in ids)
            or len(set(ids)) != len(ids)):
        raise HTTPException(400, 'Invalid lead selection.')
    allowed = set()
    for start in range(0, len(ids), 500):
        model = li.LeadSquaredLead
        records = db.query(model).filter(model.account_id == account.id,
                                         model.created_on >= li.intelligence_inception(account.id),
                                         model.prospect_id.in_(ids[start:start+500])).all()
        allowed.update(r.prospect_id for r in records if li.paid(r, account.id))
    if allowed != set(ids):
        raise HTTPException(403, 'Selection unavailable. Refresh Lead Intelligence.')
    credentials = li._get_lsq_credentials(account)
    with ThreadPoolExecutor(max_workers=3) as pool:
        contacts = list(pool.map(lambda pid: contact(credentials, pid), ids))
    if not all(contacts):
        raise HTTPException(503, 'LSQ could not verify every selected contact. Please retry the export.')
    return workbook([{**row, **person} for row, person in zip(rows, contacts)], layout)


def workbook(rows, layout='detailed'):
    from math import ceil
    specs = columns(layout)
    book = Workbook()
    sheet = book.active
    sheet.title = 'Detailed audit' if layout == 'detailed' else 'Selected leads'
    sheet.freeze_panes = 'B2'
    sheet.sheet_view.showGridLines = False
    sheet.row_dimensions[1].height = 30
    widths = []
    for col, (key, label, minimum) in enumerate(specs, 1):
        longest = max((len(line) for row in rows for line in
                       str(row.get(key) or '').splitlines()), default=0)
        width = min(62, max(minimum, len(label) + 6, longest + 4))
        widths.append(width)
        sheet.column_dimensions[get_column_letter(col)].width = width
        cell = sheet.cell(1, col, label)
        cell.font = Font(bold=True, color='FFFFFF')
        cell.fill = PatternFill('solid', fgColor='12324A')
        cell.alignment = Alignment(vertical='center')
    for index, record in enumerate(rows, 2):
        lines = 1
        for col, (key, _, _) in enumerate(specs, 1):
            value = index - 1 if key == 'serial' else record.get(key)
            cell = sheet.cell(index, col)
            if layout != 'detailed':
                if key == 'course':
                    value = value or record.get('program')
                if value in (None, '', '—'):
                    value = 'Not Recorded'
                if key == 'talk' and isinstance(value, (int, float)):
                    value = value / 86400
                    cell.number_format = '[hh]:mm:ss'
            if isinstance(value, str):
                cell.value = ILLEGAL_CHARACTERS_RE.sub('', value)
                cell.data_type = 's'
                lines = max(lines, sum(max(1, ceil(len(line) / (widths[col-1] - 3)))
                                       for line in value.splitlines()))
            elif isinstance(value, (int, float)):
                cell.value = value
            cell.alignment = Alignment(vertical='top', wrap_text=True)
            if key in ('flags', 'mismatch') and value and value != 'Not Recorded':
                cell.fill = PatternFill('solid', fgColor='FFF0CE')
            elif index % 2 == 0:
                cell.fill = PatternFill('solid', fgColor='EFF6FA')
        sheet.row_dimensions[index].height = min(405, 10 + lines * 16)
    sheet.auto_filter.ref = sheet.dimensions
    output = BytesIO()
    book.save(output)
    return output.getvalue()
