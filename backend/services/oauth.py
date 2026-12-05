"""
OAuth helpers for Google Ads and Meta Marketing API.
Generates authorization URLs, exchanges codes, stores encrypted tokens,
and converts Meta short-lived tokens to long-lived tokens.

Supports per-account OAuth app overrides for different MCC setups.
"""
import json
import os
import secrets
import urllib.parse
import urllib.request
from typing import Dict, Any, Optional
from backend.services.crypto import encrypt, decrypt
from backend.services.config import load_config
from backend.db.database import SessionLocal
from backend.db.models import Account
import logging

logger = logging.getLogger("AdOptima")


def _get_account(account_id: int) -> Optional[Account]:
    db = SessionLocal()
    try:
        return db.query(Account).filter(Account.id == account_id).first()
    finally:
        db.close()


def _account_oauth(account: Optional[Account]) -> Dict[str, Any]:
    """Return effective OAuth config: account override if set, else global config."""
    cfg = load_config()
    if not account:
        return cfg
    return {
        "google_client_id": account.google_client_id or cfg.get("google_client_id", ""),
        "google_client_secret": account.google_client_secret or cfg.get("google_client_secret", ""),
        "google_developer_token": account.google_developer_token or cfg.get("google_developer_token", ""),
        "meta_app_id": account.meta_app_id or cfg.get("meta_app_id", ""),
        "meta_app_secret": account.meta_app_secret or cfg.get("meta_app_secret", ""),
        "redirect_base_url": account.redirect_base_url or cfg.get("redirect_base_url", "http://127.0.0.1:8000"),
    }


def _require(oauth_cfg: Dict[str, Any], key: str) -> str:
    val = oauth_cfg.get(key, "")
    if not val:
        raise RuntimeError(f"Missing required OAuth config: {key}")
    return val


def _redirect_base(oauth_cfg: Dict[str, Any]) -> str:
    return oauth_cfg.get("redirect_base_url", "http://127.0.0.1:8000").rstrip("/")


# ---------------------------------------------------------------------------
# Google Ads OAuth
# ---------------------------------------------------------------------------

def get_google_auth_url(account_id: int) -> str:
    """Build Google's OAuth 2.0 URL with a state param linking to the account."""
    account = _get_account(account_id)
    oauth_cfg = _account_oauth(account)
    client_id = _require(oauth_cfg, "google_client_id")
    base = _redirect_base(oauth_cfg)
    redirect_uri = f"{base}/api/oauth/google/callback"
    state = build_state("google", account_id=account_id)
    params = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": "https://www.googleapis.com/auth/adwords",
        "access_type": "offline",
        "prompt": "consent",
        "state": state,
    }
    return "https://accounts.google.com/o/oauth2/v2/auth?" + urllib.parse.urlencode(params)


def exchange_google_code(code: str, redirect_uri: str, account_id: int) -> Optional[Dict[str, Any]]:
    account = _get_account(account_id)
    oauth_cfg = _account_oauth(account)
    client_id = _require(oauth_cfg, "google_client_id")
    client_secret = _require(oauth_cfg, "google_client_secret")
    data = urllib.parse.urlencode({
        "code": code,
        "client_id": client_id,
        "client_secret": client_secret,
        "redirect_uri": redirect_uri,
        "grant_type": "authorization_code",
    }).encode()
    req = urllib.request.Request(
        "https://oauth2.googleapis.com/token",
        data=data,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req) as resp:
            token_data = json.loads(resp.read().decode())
            return token_data
    except Exception as e:
        logger.error(f"Google token exchange failed: {e}")
        return None


def build_google_credentials(token_data: Dict[str, Any], account_id: int) -> Optional[str]:
    """Return encrypted JSON string suitable for GoogleAdsConnector."""
    account = _get_account(account_id)
    oauth_cfg = _account_oauth(account)
    client_id = oauth_cfg.get("google_client_id") or oauth_cfg.get("client_id", "")
    client_secret = oauth_cfg.get("google_client_secret") or oauth_cfg.get("client_secret", "")
    developer_token = oauth_cfg.get("google_developer_token") or oauth_cfg.get("developer_token", "")
    refresh_token = token_data.get("refresh_token") or token_data.get("access_token")
    if not refresh_token:
        return None
    login_customer_id = ""
    if account:
        login_customer_id = (account.google_login_customer_id or "").replace("-", "")
    creds = {
        "developer_token": developer_token,
        "client_id": client_id,
        "client_secret": client_secret,
        "refresh_token": refresh_token,
        "login_customer_id": login_customer_id,
    }
    return encrypt(json.dumps(creds))


# ---------------------------------------------------------------------------
# Meta Marketing API OAuth
# ---------------------------------------------------------------------------

def get_meta_auth_url(account_id: int) -> str:
    account = _get_account(account_id)
    oauth_cfg = _account_oauth(account)
    app_id = _require(oauth_cfg, "meta_app_id")
    base = _redirect_base(oauth_cfg)
    redirect_uri = f"{base}/api/oauth/meta/callback"
    state = build_state("meta", account_id=account_id)
    params = {
        "client_id": app_id,
        "redirect_uri": redirect_uri,
        "scope": "ads_read" if account and account.name.strip().casefold() == "mantri webcity" else "ads_read,ads_management",
        "response_type": "code",
        "state": state,
    }
    return "https://www.facebook.com/v18.0/dialog/oauth?" + urllib.parse.urlencode(params)


def exchange_meta_code(code: str, redirect_uri: str, account_id: int) -> Optional[Dict[str, Any]]:
    account = _get_account(account_id)
    oauth_cfg = _account_oauth(account)
    app_id = _require(oauth_cfg, "meta_app_id")
    app_secret = _require(oauth_cfg, "meta_app_secret")
    params = {
        "client_id": app_id,
        "client_secret": app_secret,
        "redirect_uri": redirect_uri,
        "code": code,
    }
    url = "https://graph.facebook.com/v18.0/oauth/access_token?" + urllib.parse.urlencode(params)
    try:
        with urllib.request.urlopen(url) as resp:
            return json.loads(resp.read().decode())
    except Exception as e:
        logger.error(f"Meta token exchange failed: {e}")
        return None


def extend_meta_token(short_lived_token: str, account_id: int) -> Optional[str]:
    """Exchange short-lived user token for a 60-day long-lived token."""
    account = _get_account(account_id)
    oauth_cfg = _account_oauth(account)
    app_id = _require(oauth_cfg, "meta_app_id")
    app_secret = _require(oauth_cfg, "meta_app_secret")
    params = {
        "grant_type": "fb_exchange_token",
        "client_id": app_id,
        "client_secret": app_secret,
        "fb_exchange_token": short_lived_token,
    }
    url = "https://graph.facebook.com/v18.0/oauth/access_token?" + urllib.parse.urlencode(params)
    try:
        with urllib.request.urlopen(url) as resp:
            data = json.loads(resp.read().decode())
            return data.get("access_token", short_lived_token)
    except Exception as e:
        logger.error(f"Meta long-lived token exchange failed: {e}; using short-lived token")
        return short_lived_token


def build_meta_credentials(token_data: Dict[str, Any], account_id: int) -> Optional[str]:
    access_token = token_data.get("access_token")
    if not access_token:
        return None
    # Webcity may reconnect reporting with its own credential even if the global
    # system-user token is expired. Its account credential already takes priority
    # in get_meta_access_token; leave every other client's existing behavior alone.
    if os.environ.get("META_SYSTEM_USER_TOKEN"):
        account = _get_account(account_id)
        if not account or account.name.strip().casefold() != "mantri webcity":
            return None
    long_token = extend_meta_token(access_token, account_id)
    creds = {"access_token": long_token}
    return encrypt(json.dumps(creds))


# ---------------------------------------------------------------------------
# State helpers
# ---------------------------------------------------------------------------

def build_state(platform: str, **claims) -> str:
    from datetime import timedelta
    from backend.routes.auth import create_access_token

    return create_access_token(
        {**claims, "platform": platform, "aud": "oauth-state", "jti": secrets.token_urlsafe(16)},
        expires_delta=timedelta(minutes=10),
    )


def parse_state(token: Optional[str]) -> Optional[Dict[str, Any]]:
    from jose import JWTError, jwt
    from backend.routes.auth import ALGORITHM, SECRET_KEY

    if not token:
        return None
    try:
        return jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM], audience="oauth-state",
                          options={"require_aud": True, "require_exp": True})
    except JWTError:
        return None


# ---------------------------------------------------------------------------
# AdGuard SaaS OAuth (self-serve, Ryze-style)
# ---------------------------------------------------------------------------

def get_adguard_auth_url(adguard_account_id: int, admin_initiated: bool = False) -> str:
    """Google OAuth URL for an AdGuard workspace. Same flow as Account connect,
    state links to adguard_accounts.id instead. select_account forces Google's
    account chooser on EVERY connect so users can add multiple Gmail identities."""
    cfg = load_config()
    client_id = _require(cfg, "google_client_id")
    base = _redirect_base(cfg)
    redirect_uri = f"{base}/api/adguard/oauth/callback"
    state = build_state("adguard_google", adguard_account_id=adguard_account_id, admin_initiated=admin_initiated)
    params = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": "openid email https://www.googleapis.com/auth/adwords https://www.googleapis.com/auth/userinfo.email",
        "access_type": "offline",
        "prompt": "consent select_account",
        "state": state,
    }
    return "https://accounts.google.com/o/oauth2/v2/auth?" + urllib.parse.urlencode(params)


def _effective_ads_creds(creds_plain: Dict[str, Any]) -> Dict[str, Any]:
    """Merge stored per-connection creds with current env config.

    Customers connect BEFORE the owner finishes platform setup — stored blobs
    can lack developer_token/client fields. Env (Railway) is always the
    owner-controlled truth, so it fills any gaps. Customers never see config.
    """
    cfg = load_config()
    return {
        "refresh_token": creds_plain.get("refresh_token") or "",
        "client_id": creds_plain.get("client_id") or cfg.get("google_client_id", ""),
        "client_secret": creds_plain.get("client_secret") or cfg.get("google_client_secret", ""),
        "developer_token": creds_plain.get("developer_token") or cfg.get("google_developer_token", ""),
        "login_customer_id": creds_plain.get("login_customer_id") or "",
    }


def discover_google_ads_customers_detailed(credentials_json_encrypted: str) -> Dict[str, Any]:
    """Like discover_google_ads_customers but returns {'accounts': [...], 'error': str|None}
    so the Re-scan endpoint can surface the real failure to the user."""
    try:
        from google.ads.googleads.client import GoogleAdsClient

        creds_plain = json.loads(decrypt(credentials_json_encrypted))
        merged = _effective_ads_creds(creds_plain)
        refresh_token = merged["refresh_token"]
        client_id = merged["client_id"]
        client_secret = merged["client_secret"]
        developer_token = merged["developer_token"]
        if not all([refresh_token, client_id, client_secret, developer_token]):
            missing = [k for k, v in (("refresh_token", refresh_token), ("client_id", client_id), ("client_secret", client_secret), ("developer_token", developer_token)) if not v]
            return {"accounts": [], "error": f"setup incomplete on the platform side (missing: {', '.join(missing)}) — the owner has been notified; try again shortly"}

        client = GoogleAdsClient.load_from_dict({
            "developer_token": developer_token,
            "client_id": client_id,
            "client_secret": client_secret,
            "refresh_token": refresh_token,
            "use_proto_plus": True,
        })

        ga_service = client.get_service("GoogleAdsService")
        results = {}
        direct_managers = []
        errors = []

        # 1. Top-level accessible customers
        try:
            customer_service = client.get_service("CustomerService")
            resp = customer_service.list_accessible_customers()
            resource_names = list(resp.resource_names)
        except Exception as e:
            return {"accounts": [], "error": f"list_accessible_customers failed: {e}"}

        def _describe(customer_id: str):
            try:
                query = (
                    "SELECT customer.descriptive_name, customer.manager, customer.status "
                    "FROM customer WHERE customer.id = " + customer_id
                )
                row = next(iter(ga_service.search(customer_id=customer_id, query=query)))
                return {
                    "id": customer_id,
                    "formatted": f"{customer_id[:3]}-{customer_id[3:6]}-{customer_id[6:]}",
                    "name": row.customer.descriptive_name or customer_id,
                    "manager": bool(row.customer.manager),
                    "selected": False,
                }
            except Exception as e:
                errors.append(f"describe {customer_id}: {e}")
                return None

        for rn in resource_names[:20]:
            customer_id = rn.split("/")[-1]
            info = _describe(customer_id)
            if info is None:
                continue
            if info["manager"]:
                direct_managers.append(customer_id)
                continue
            results[info["id"]] = info

        # 2. MCC traversal (depth 2 for nested MCCs)
        seen = set(direct_managers)
        frontier = list(direct_managers)
        for _ in range(2):
            for mgr in frontier:
                try:
                    query = (
                        "SELECT client_customer.id, client_customer.descriptive_name, "
                        "client_customer.manager, client_customer.status "
                        "FROM customer_client "
                        "WHERE client_customer.manager = false AND client_customer.status = 'ENABLED' "
                        f"AND client_customer.id != {mgr}"
                    )
                    for row in ga_service.search(customer_id=mgr, query=query):
                        cc = row.client_customer
                        cid = str(cc.id)
                        if cid not in results and cid not in seen:
                            results[cid] = {
                                "id": cid,
                                "formatted": f"{cid[:3]}-{cid[3:6]}-{cid[6:]}",
                                "name": cc.descriptive_name or cid,
                                "manager": False,
                                "selected": False,
                            }
                except Exception as e:
                    errors.append(f"MCC {mgr}: {str(e)[:200]}")
            frontier = []

        accounts = list(results.values())
        if accounts:
            return {"accounts": accounts, "error": None}
        if errors:
            return {"accounts": [], "error": "; ".join(errors[:3])}
        return {"accounts": [], "error": "no accessible customers returned by Google (token valid but nothing linked)"}
    except Exception as e:
        return {"accounts": [], "error": f"{type(e).__name__}: {str(e)[:300]}"}


def discover_google_ads_customers(credentials_json_encrypted: str) -> list:
    """After OAuth connect, call listAccessibleCustomers + CustomerService to
    enumerate reachable Google Ads customer accounts.

    Traverses the MCC tree: listAccessibleCustomers returns manager accounts
    (MCCs); their client accounts are resolved via customer_client (manager-link
    traversal, depth 3). Direct non-manager accounts are included too.

    Returns list of {"id": "123-456-7890", "name": "...", "manager": bool}.
    Empty list on any failure (never raises — connect must not break).
    """
    try:
        from google.ads.googleads.client import GoogleAdsClient
        import google.oauth2.credentials as oauth_credentials

        creds_plain = json.loads(decrypt(credentials_json_encrypted))
        refresh_token = creds_plain.get("refresh_token") or ""
        client_id = creds_plain.get("client_id") or ""
        client_secret = creds_plain.get("client_secret") or ""
        developer_token = creds_plain.get("developer_token") or ""
        if not all([refresh_token, client_id, client_secret, developer_token]):
            logger.warning("[AdGuard] OAuth discovery skipped: incomplete credentials")
            return []

        client = GoogleAdsClient.load_from_dict({
            "developer_token": developer_token,
            "client_id": client_id,
            "client_secret": client_secret,
            "refresh_token": refresh_token,
            "use_proto_plus": True,
        })

        ga_service = client.get_service("GoogleAdsService")
        results = {}
        direct_managers = []

        # 1. Top-level accessible customers
        customer_service = client.get_service("CustomerService")
        resp = customer_service.list_accessible_customers()
        resource_names = list(resp.resource_names)
        login_customer_id = creds_plain.get("login_customer_id") or ""

        def _describe(customer_id: str, via_login: str = None):
            """Fetch name/manager for a customer; returns dict or None."""
            try:
                kwargs = {"customer_id": customer_id}
                if customer_id != customer_id.strip():
                    return None
                query = (
                    "SELECT customer.descriptive_name, customer.manager, customer.status "
                    "FROM customer WHERE customer.id = " + customer_id
                )
                row = next(iter(ga_service.search(**kwargs)))
                return {
                    "id": customer_id,
                    "formatted": f"{customer_id[:3]}-{customer_id[3:6]}-{customer_id[6:]}",
                    "name": row.customer.descriptive_name or customer_id,
                    "manager": bool(row.customer.manager),
                    "selected": False,
                }
            except Exception as e:
                logger.info(f"[AdGuard] could not read details for customer {customer_id}: {e}")
                return None

        def _add(result: dict):
            if result and result["id"] not in results:
                results[result["id"]] = result

        # 2. Describe each accessible customer
        for rn in resource_names[:20]:
            customer_id = rn.split("/")[-1]
            info = _describe(customer_id)
            if info is None:
                continue
            if info["manager"]:
                direct_managers.append(customer_id)
                # Manager accounts themselves are not lead targets; skip adding
                continue
            _add(info)

        # 3. Traverse MCC trees: pull client accounts under each manager (depth 2)
        seen_managers = set(direct_managers)
        frontier = list(direct_managers)
        for _ in range(2):  # depth 2 handles nested MCCs
            next_frontier = []
            for mgr in frontier:
                try:
                    query = (
                        "SELECT client_customer.id, client_customer.descriptive_name, "
                        "client_customer.manager, client_customer.status "
                        "FROM customer_client "
                        "WHERE client_customer.manager = false AND client_customer.status = 'ENABLED' "
                        f"AND client_customer.id != {mgr}"
                    )
                    rows = ga_service.search(customer_id=mgr, query=query)
                    for row in rows:
                        cc = row.client_customer
                        cid = str(cc.id)
                        if cid in results or cid in seen_managers:
                            continue
                        child = {
                            "id": cid,
                            "formatted": f"{cid[:3]}-{cid[3:6]}-{cid[6:]}",
                            "name": cc.descriptive_name or cid,
                            "manager": False,
                            "selected": False,
                        }
                        results[cid] = child
                except Exception as e:
                    logger.info(f"[AdGuard] MCC traversal failed for {mgr}: {e}")
                seen_managers.add(mgr)
            frontier = next_frontier

        out = list(results.values())
        logger.info(f"[AdGuard] discovered {len(out)} Google Ads customers (managers: {len(direct_managers)})")
        return out
    except Exception as e:
        logger.error(f"[AdGuard] Google Ads customer discovery failed: {e}")
        return []
        return []
