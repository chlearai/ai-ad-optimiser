"""DSU2-specific Meta connection. Keep reporting credentials independent."""
import secrets
from hashlib import sha256
from urllib.parse import urlencode

import requests
from fastapi.responses import RedirectResponse

from backend.db.models import Account, AppSetting
from backend.services import dsu_intake as intake
from backend.services.crypto import encrypt
from backend.services.oauth import _account_oauth, build_state

COOKIE = "__Host-dsu-one"
CALLBACK = "https://ai-ad-optimiser-production-dd12.up.railway.app/api/oauth/meta/callback"
SCOPES = "pages_show_list,pages_read_engagement,pages_manage_ads,leads_retrieval,ads_read"


def begin(account, response):
    nonce = secrets.token_urlsafe(32)
    response.set_cookie(COOKIE, nonce, secure=True, httponly=True, samesite="lax", max_age=600, path="/")
    response.headers["Cache-Control"] = "no-store"
    state = build_state("dsu-one-meta", account_id=1, binding=sha256(nonce.encode()).hexdigest())
    return "https://www.facebook.com/v25.0/dialog/oauth?" + urlencode({
        "client_id": _account_oauth(account)["meta_app_id"], "redirect_uri": CALLBACK,
        "response_type": "code", "state": state, "scope": SCOPES, "auth_type": "rerequest"})


def page_token(account, code):
    config = _account_oauth(account)

    def exchange(**fields):
        res = requests.get("https://graph.facebook.com/v25.0/oauth/access_token",
                           params=dict(client_id=config["meta_app_id"], client_secret=config["meta_app_secret"],
                                       **fields), timeout=15, allow_redirects=False)
        return res.json()["access_token"]

    initial = exchange(redirect_uri=CALLBACK, code=code)
    long_token = exchange(grant_type="fb_exchange_token", fb_exchange_token=initial)
    page = intake.graph_get(intake.PAGE, long_token, {"fields": "id,access_token"})
    if page.get("id") != intake.PAGE:
        raise intake.Stop("DSU Page mismatch")
    token = intake.verify_form(page["access_token"])
    intake.check_read(token)
    return token


def finish(db, request, payload, code):
    result = "failed"
    nonce = request.cookies.get(COOKIE, "")
    if (nonce and payload.get("account_id") == 1 and
            secrets.compare_digest(sha256(nonce.encode()).hexdigest(), payload.get("binding", ""))):
        try:
            account = db.query(Account).filter_by(id=1, name="DSU").one()
            token = page_token(account, code)
            entry = db.query(AppSetting).filter_by(key=intake.TOKEN_KEY).one_or_none()
            if entry is None:
                entry = AppSetting(key=intake.TOKEN_KEY)
                db.add(entry)
            entry.value = encrypt(token)
            db.commit()
            result = "ok"
        except Exception:
            db.rollback()
    response = RedirectResponse("/auto-agents/dsu-one?meta_check=" + result, status_code=303)
    response.delete_cookie(COOKIE, path="/", secure=True, httponly=True, samesite="lax")
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Cache-Control"] = "no-store"
    return response
