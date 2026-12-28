"""DSU B.Tech intake. No browser state and no local ledger."""
from datetime import datetime, timedelta, timezone
import json
import os
import re

from backend.services.mantri_meta_leads import graph_get, graph_rows

PAGE = "196673630193753"
FORM = "1214563917695357"
NAME = "CHLEAR_DSU_BTech_Bangalore_Meta_InstantForm_20261228"
SHEET = "1spLDSpy-0OJGB7X62LZaoi0BkSivvhYd9C8wGLqtsDg"
IST = timezone(timedelta(hours=5, minutes=30))
HEADERS = "Submitted (IST)|Full name|Phone number|Email|B.Tech course|12th / PUC status|Entrance exam|Education level|LSQ status|LSQ contact ID|Checked (IST)|Review notes|Meta lead ID|Form ID|Form name|Campaign ID|Campaign name|Ad set ID|Ad set name|Ad ID|Ad name|Platform|Organic".split("|")
ATTRS = "campaign_id,campaign_name,adset_id,adset_name,ad_id,ad_name,platform,is_organic"


class Stop(RuntimeError):
    """Messages must contain no lead data or credentials."""


TOKEN_KEY = "dsu_one_page_196673630193753"


def verify_form(token):
    if not token:
        raise Stop("Connect DSU Meta lead access")
    form = next((f for f in graph_rows(PAGE + "/leadgen_forms", token, "id,name,status")
                 if f.get("id") == FORM), {})
    if (form.get("name"), form.get("status")) != (NAME, "ACTIVE"):
        raise Stop("Check DSU Page, form and active status")
    return token


def form_token(account):
    from backend.db.models import AppSetting
    from backend.services.crypto import decrypt
    from sqlalchemy.orm import object_session
    if account.id != 1 or account.name != "DSU":
        raise Stop("DSU account mismatch")
    saved = object_session(account).query(AppSetting).filter_by(key=TOKEN_KEY).one_or_none()
    token = decrypt(saved.value) if saved else os.getenv("DSU_META_LEADS_TOKEN")
    return verify_form(token)


def check_read(token):
    result = graph_get(FORM + "/leads", token, {"fields": "id", "limit": 1})
    if not isinstance(result.get("data"), list):
        raise Stop("Check Meta lead read permission")


def submissions(account):
    token = form_token(account)
    return list(graph_rows(FORM + "/leads", token, "id,form_id,created_time,field_data," + ATTRS))


def lead_row(lead):
    if lead.get("form_id") != FORM or not re.fullmatch(r"[0-9]+", lead.get("id", "")):
        raise Stop("Unexpected Meta submission identity")
    answers = {}
    review = False
    for item in lead["field_data"]:
        key = re.sub("[^a-z0-9]", "", item["name"].lower())
        for field, pattern in (("course", "course|speciali[sz]ation"), ("status", "12th|puc"),
                               ("exam", "entranceexam"), ("education", "educationlevel"),
                               ("name", "fullname"), ("email", "email"), ("phone", "phonenumber")):
            if re.search(pattern, key):
                if field in answers:
                    review = True
                answers[field] = "\n".join(item["values"])
                break
        else:
            review = True
    stamp = datetime.fromisoformat(lead["created_time"]).astimezone(IST).strftime("%Y-%m-%d %H:%M:%S")
    data = [answers.get(k, "") for k in ("name", "phone", "email", "course", "status", "exam", "education")]
    review |= bool(lead.get("is_test") or any(re.search(r"(?i)\b(test|dummy)\b", s) for s in data[:3]))
    flags = ["Review", "", "", "Check test or unmapped answers"] if review else ["Pending", "", "", ""]
    return [stamp, *data, *flags, lead["id"], FORM, NAME,
            *[str(lead[k]) if lead.get(k) is not None else "" for k in ATTRS.split(",")]]


class Sheet:
    def __init__(self, credentials):
        from google.auth.transport.requests import AuthorizedSession
        self.session = AuthorizedSession(credentials)
        self.url = "https://sheets.googleapis.com/v4/spreadsheets/" + SHEET
        meta = self.call("GET", "", params={"fields": "sheets.properties"})
        if not any(s["properties"]["sheetId"] == 0 and s["properties"]["title"] == "Sheet1"
                   for s in meta["sheets"]):
            raise Stop("Sheet1 identity changed")

    def call(self, method, path, **kwargs):
        result = self.session.request(method, self.url + path, timeout=20, allow_redirects=False, **kwargs)
        if result.status_code != 200:
            raise Stop("Check DSU Google Sheet permissions")
        return result.json()

    def read(self, cells):
        return self.call("GET", "/values/Sheet1!" + cells,
                         params={"valueRenderOption": "FORMULA"}).get("values", [])

    def index(self):
        rows = self.read("A1:W")
        if not rows or rows[0] != HEADERS:
            raise Stop("Check Sheet1 headers")
        result = {}
        for number, row in enumerate(rows[1:], 2):
            if not row:
                continue
            if len(row) < 15 or not row[12] or row[12] in result or row[13:15] != [FORM, NAME]:
                raise Stop("Check Sheet1 submission IDs")
            result[row[12]] = (number, row + [""] * (23 - len(row)))
        return result

    def append(self, row):
        self.call("POST", "/values/Sheet1!A1:W:append", params={
            "valueInputOption": "RAW", "insertDataOption": "INSERT_ROWS"}, json={"values": [row]})
        number, written = self.index()[row[12]]
        if written != row:
            raise Stop("Verify appended row")
        return number

    def mark(self, number, row, status, contact="", note=""):
        cells = f"A{number}:W{number}"
        before = self.read(cells)[0]
        if before + [""] * (23 - len(before)) != row:
            raise Stop("Sheet row changed during processing")
        fields = [status, contact, datetime.now(IST).strftime("%Y-%m-%d %H:%M:%S"), note]
        self.call("PUT", f"/values/Sheet1!I{number}:L{number}", params={"valueInputOption": "RAW"},
                  json={"values": [fields]})
        row[8:12] = fields
        after = self.read(cells)[0]
        if after + [""] * (23 - len(after)) != row:
            raise Stop("Verify LSQ status write")


class CRM:
    def __init__(self, account):
        self.base = (account.lsq_base_url or "").rstrip("/").removesuffix("/v2")
        if (account.id != 1 or account.name != "DSU" or self.base != "https://api-in21.leadsquared.com"
                or not account.lsq_access_key or not account.lsq_secret_key):
            raise Stop("Check DSU LeadSquared connection")
        self.auth = {"accessKey": account.lsq_access_key, "secretKey": account.lsq_secret_key}

    def call(self, endpoint, query=None, body=None):
        import requests
        response = requests.request("GET" if body is None else "POST",
                                    self.base + "/v2/LeadManagement.svc/" + endpoint,
                                    params={**self.auth, **(query or {})}, json=body,
                                    allow_redirects=False, timeout=20)
        if response.status_code != 200:
            raise Stop("Check LeadSquared API access or field mapping")
        return response.json()

    def lookup(self, row):
        phone = re.sub(r"\D", "", row[2])[-10:]
        matches = self.call("RetrieveLeadByPhoneNumber", {"phone": phone})
        emails = self.call("Leads.GetByEmailaddress", {"emailaddress": row[3].strip()})
        if not isinstance(matches, list) or not isinstance(emails, list):
            raise Stop("Unexpected LeadSquared search result")
        hits = {str(item["ProspectID"]).lower(): item for item in matches + emails}
        if not hits:
            return None
        if len(hits) != 1:
            return "Review", "", "Multiple contacts matched"
        key, item = next(iter(hits.items()))
        numbers = [re.sub(r"\D", "", str(item.get(k) or ""))[-10:] for k in ("Phone", "Mobile")]
        email = (item.get("EmailAddress") or "").strip().lower()
        if (not key or not item.get("ProspectAutoId") or (any(numbers) and phone not in numbers)
                or (email and email != row[3].strip().lower()) or (not email and phone not in numbers)):
            return "Review", "", "Check conflicting contact details"
        return "Existing", str(item["ProspectAutoId"]), key

    def create(self, row):
        attrs = {"FirstName": row[1].strip(), "Phone": "+91-" + re.sub(r"\D", "", row[2])[-10:],
                 "EmailAddress": row[3].strip(), "Source": "CHL-Meta", "SourceCampaign": row[16],
                 "mx_Application_Course": row[4]}
        result = self.call("Lead.Create", body=[{"Attribute": k, "Value": v} for k, v in attrs.items()])
        if result.get("Status") != "Success":
            raise Stop("Unconfirmed LeadSquared creation")
        return result["Message"]["Id"].lower()


def reconcile(sheet, crm, leads):
    known = sheet.index()
    seen = set()
    created = 0
    for lead in leads:
        source = lead_row(lead)
        key = source[12]
        if key in seen:
            continue
        seen.add(key)
        if key in known:
            number, row = known[key]
            if row[8] != "Pending":
                continue
            if row[:8] != source[:8] or row[12:] != source[12:] or source[8] != "Pending" or row[9]:
                sheet.mark(number, row, "Review", row[9], "Reconcile row with Meta")
                continue
        else:
            row = source
            number = sheet.append(row)
            if row[8] != "Pending":
                continue
        if (not all(s.strip() for s in row[1:8]) or not row[16].strip()
                or not re.fullmatch(r"(?:91)?[6-9]\d{9}", re.sub(r"[ +()\-]", "", row[2]))
                or not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", row[3].strip())):
            sheet.mark(number, row, "Review", "", "Check required fields and campaign")
            continue
        hit = crm.lookup(row)
        if hit:
            status, contact, detail = hit
            sheet.mark(number, row, status, contact, detail if status == "Review" else "")
            continue
        # Durable guard before the one non-idempotent call. A crash cannot trigger a second POST.
        sheet.mark(number, row, "Review", "", "Reconcile possible creation before retry")
        uid = crm.create(row)
        hit = crm.lookup(row)
        if not hit or hit[0] != "Existing" or hit[2] != uid:
            raise Stop("Reconcile unconfirmed contact in Sheet1")
        sheet.mark(number, row, "Created", hit[1])
        created += 1
    for key, (number, row) in known.items():
        if row[8] == "Pending" and key not in seen:
            sheet.mark(number, row, "Review", row[9], "Submission unavailable for Meta verification")
    return created


def connect_sheet(account):
    from google.oauth2.service_account import Credentials
    raw = os.environ.get("DSU_GOOGLE_SA_JSON")
    if raw:
        credentials = Credentials.from_service_account_info(
            json.loads(raw), scopes=["https://www.googleapis.com/auth/spreadsheets"])
    elif account.crm_credentials:
        from backend.services.crypto import decrypt
        from backend.services.excel_to_sheets import _get_sheets_credentials
        config = json.loads(decrypt(account.crm_credentials))
        credentials = _get_sheets_credentials(config.get("sheets_refresh_token"))
    else:
        raise Stop("Configure DSU_GOOGLE_SA_JSON and share Sheet1 with that service account")
    return Sheet(credentials)


def diagnostics(account):
    """Read-only checks. No applicant answers, CRM writes or Sheet updates."""
    try:
        check_read(form_token(account))
        meta = "DSU2 form and lead read access verified."
    except Exception:
        meta = "Check DSU Page permissions and DSU_META_LEADS_TOKEN."
    try:
        sheet = connect_sheet(account)
        if sheet.read("A1:W1") != [HEADERS]:
            google = "Check Sheet1 headers."
        else:
            google = "Sheet1 connected. All 23 headers verified."
    except Exception:
        google = "Check DSU_GOOGLE_SA_JSON or DSU Sheets authorization."
    try:
        crm = CRM(account)
        phone = crm.call("RetrieveLeadByPhoneNumber", {"phone": "0000000000"})
        email = crm.call("Leads.GetByEmailaddress", {"emailaddress": "dsu-one-check-42965@example.invalid"})
        if not isinstance(phone, list) or not isinstance(email, list):
            raise Stop("Unexpected lookup response")
        lsq = "DSU LeadSquared phone and email lookups verified. Contact creation untested."
    except Exception:
        lsq = "Check DSU LeadSquared credentials and API host."
    return {"checks": [meta, google, lsq]}


def run():
    from backend.db.database import SessionLocal
    from backend.db.models import Account
    from backend.db.mini_robos_models import RoboAgent
    from backend.services import dsu_one
    stage = "DSU registration"
    try:
        with SessionLocal.begin() as db:
            agent = db.query(RoboAgent).filter_by(slug=dsu_one.SLUG).with_for_update(nowait=True).one()
            if agent.paused:
                return 0
            if agent.account_id != 1 or agent.job_ref != dsu_one.JOB:
                raise Stop("DSU agent account mismatch")
            account = db.query(Account).filter_by(id=1, name="DSU").one()
            stage = "Meta Page lead retrieval"
            leads = submissions(account)
            stage = "Google Sheets authorization"
            sheet = connect_sheet(account)
            stage = "LeadSquared and sheet reconciliation"
            return reconcile(sheet, CRM(account), leads)
    except Stop:
        raise
    except Exception:
        raise Stop("Check " + stage) from None
