"""Read-only cloud check for the 20 December Webcity spend."""
from datetime import date
import io, json, os
from decimal import Decimal
from openpyxl import load_workbook
from backend.services.webcity_spend import (
    ACCOUNT, TARGET, locate, fetch_meta_insights, prepare
)

DAY = date(2026, 12, 20)


def check(raw, amount):
    book = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
    try:
        inputs, ppc = book['Inputs'], book['PPC MIS']
        c = 'C' + str(locate(inputs, DAY))
        g = 'G' + str(locate(ppc, DAY))
        def money(value):
            if type(value) not in (float, int):
                return 'unavailable'
            return format(Decimal(str(value)), '.2f')
        left, right = money(inputs[c].value), money(ppc[g].value)
        message = f'Meta INR {amount:.2f}, Inputs {c} {left}, PPC MIS {g} {right}'
        try:
            linked = prepare(raw, DAY, amount) == raw
        except ValueError:
            linked = False
        if not linked:
            return 'Review input or formula. ' + message
        if left != right or left != format(amount, '.2f'):
            return 'PPC saved value missing or different. ' + message
        return 'Matched. ' + message
    finally:
        book.close()


def verify():
    from backend.db.database import SessionLocal
    from backend.db.models import Account
    from backend.db.mini_robos_models import RoboAgent, RoboAudit, RoboRun
    from google.auth.transport.requests import AuthorizedSession
    from google.oauth2.service_account import Credentials
    from datetime import datetime, timedelta
    from backend.services.mantri_performance import IST
    with SessionLocal.begin() as db:
        agent = db.query(RoboAgent).filter_by(slug='webcity-meta-spend').one()
        start = datetime(2026, 12, 21, 6, tzinfo=IST)
        run = db.query(RoboRun).filter(RoboRun.agent_id == agent.id,
            RoboRun.started_at >= start, RoboRun.started_at < start + timedelta(minutes=15)
            ).order_by(RoboRun.started_at.desc()).first()
        status = run.status if run else 'no run recorded'
        step = 'Meta lookup'
        try:
            account = db.query(Account).filter(Account.meta_external_id.in_((ACCOUNT,'act_'+ACCOUNT))).one()
            rows, _ = fetch_meta_insights(account, DAY, DAY)
            if len(rows) != 1 or rows[0]['date_start'] != str(DAY):
                raise ValueError('Unexpected date')
            amount = Decimal(str(rows[0]['spend']))
            step = 'Drive download'
            creds = Credentials.from_service_account_info(json.loads(os.environ['MANTRI_GOOGLE_SA_JSON']),
                scopes=['https://www.googleapis.com/auth/drive.readonly'])
            with AuthorizedSession(creds) as session:
                response = session.get('https://www.googleapis.com/drive/v3/files/'+TARGET+
                    '?alt=media&supportsAllDrives=true', timeout=45)
                response.raise_for_status()
            step = 'Workbook date and cell check'
            result = check(response.content, amount)
        except Exception as exc:
            result = f'{step} failed ({type(exc).__name__}). Spend unconfirmed.'
        message = f'Webcity 20 Dec 2026. 6 AM run {status}. {result}'
        db.add(RoboAudit(agent_id=agent.id, who='Cloud verification', action=message, detail={}))
