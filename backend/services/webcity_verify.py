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
    send_private("verification", message)


def send_private(label, message):
    import re
    import time
    from backend.db.database import SessionLocal
    from backend.db.models import User, NotificationSetting
    from backend.db.mini_robos_models import RoboAudit, RoboAgent
    who = 'Webcity WA ' + label + ' 20261220'
    with SessionLocal.begin() as db:
        agent = db.query(RoboAgent).filter_by(slug='webcity-meta-spend').with_for_update().one()
        if db.query(RoboAudit).filter_by(agent_id=agent.id, who=who).first():
            return
        user = db.query(User).filter_by(email='shekhar@chlear.in', full_name='Shekhar Raju', is_active=True).one_or_none()
        mobile = re.sub(r'[\s()-]', '', (user.mobile or '') if user else '')
        if re.fullmatch(r'(?:91)?[6-9]\d{9}', mobile):
            mobile = '+91' + mobile[-10:]
        setting = db.query(NotificationSetting).filter_by(channel='whatsapp').one_or_none()
        config = (setting.config or {}) if setting and setting.enabled else {}
        sid = config.get('account_sid') or os.getenv('TWILIO_ACCOUNT_SID')
        token = config.get('auth_token') or os.getenv('TWILIO_AUTH_TOKEN')
        sender = config.get('from_number') or os.getenv('TWILIO_WHATSAPP_FROM')
        reason = 'sending'
        if not re.fullmatch(r'\+91[6-9]\d{9}', mobile):
            reason = 'invalid or unavailable profile mobile'
        elif setting and not setting.enabled:
            reason = 'WhatsApp channel disabled'
        elif not all((sid,token,sender)):
            reason = 'Twilio WhatsApp sender credentials missing'
        audit = RoboAudit(agent_id=agent.id, who=who, action='WhatsApp '+label+' — '+reason, detail={})
        db.add(audit)
        db.flush()
        audit_id = audit.id
    if reason != 'sending':
        return
    try:
        from twilio.rest import Client
        client = Client(sid, token)
        sent = client.messages.create(from_='whatsapp:'+sender.removeprefix('whatsapp:'),
                                      to='whatsapp:'+mobile, body=message)
        for _ in range(6):
            if sent.status in ('delivered','read','failed','undelivered'):
                break
            time.sleep(3)
            sent = client.messages(sent.sid).fetch()
        result = str(sent.status) + (' '+str(sent.error_code) if sent.error_code else '')
    except Exception as exc:
        result = type(exc).__name__+' '+str(getattr(exc,'code',''))
    with SessionLocal.begin() as db:
        db.get(RoboAudit,audit_id).action = 'WhatsApp '+label+' — '+result


def test_private():
    send_private('test', 'Hi Shekhar, this is a test of the Mantri Webcity WhatsApp alert for the 6:15 AM IST Meta spend verification.')
