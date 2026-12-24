"""
AdOptima AI - Google Ads Optimization Assistant
FastAPI application entry point.
"""
import os
import logging
from fastapi import Depends, FastAPI, Request
from backend.api_access import authorize_api
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, FileResponse, JSONResponse
from fastapi.middleware.cors import CORSMiddleware

from backend.routes import config, campaigns, search_terms, negatives, optimizations, logs, chat, auth, reports, accounts, audits, notifications, oauth, crm, revenueops, dsu_report, dsi_report, mantri, voice, categories, activity_log, mis_mantri, salesforce_mantri
from backend.routes import crashclub
from backend.routes import adguard
from backend.routes import adguard_support
from backend.routes import sakha
from backend.routes import mini_robos
from backend.routes import adguard_v1
from backend.routes import billing, exotel
from backend.routes.billing_desk import router as billing_desk_router
from fastapi.staticfiles import StaticFiles

from backend.db.database import init_db
from backend.services.scheduler import start_scheduler, stop_scheduler

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("AdOptima")

api_docs_enabled = os.getenv("ENABLE_API_DOCS", "").lower() == "true"
app = FastAPI(
    title="AdOptima AI - Google Ads Optimization",
    dependencies=[Depends(authorize_api)],
    docs_url="/docs" if api_docs_enabled else None,
    redoc_url="/redoc" if api_docs_enabled else None,
    openapi_url="/openapi.json" if api_docs_enabled else None,
)

# Mount static files directory for AdGuard tag and assets
static_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "frontend", "static")
if not os.path.exists(static_dir):
    os.makedirs(static_dir, exist_ok=True)
app.mount("/static", StaticFiles(directory=static_dir), name="static")

@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    details = [{"loc": e["loc"], "type": e["type"], "msg": e["msg"]} for e in exc.errors()]
    return JSONResponse(status_code=422, content={"detail": details})


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    # Full traceback stays in server logs; the client only gets a generic message.
    logger.error(
        "Unhandled %s for %s %s",
        type(exc).__name__,
        request.method,
        request.url.path,
        exc_info=(type(exc), exc, exc.__traceback__),
    )
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error"}
    )

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def security_headers_middleware(request: Request, call_next):
    """Security headers on every response: HSTS, no-sniff, referer policy, frame guard."""
    response = await call_next(request)
    response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "SAMEORIGIN"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["X-Robots-Tag"] = "noindex, nofollow"  # app pages stay out of search engines
    return response

# Register API routes
from backend.routes import tlg
app.include_router(tlg.router)
from backend.routes import bhago
app.include_router(bhago.router)
from backend.routes import saburi
app.include_router(saburi.router)
from backend.routes import mantri_webcity_mis
app.include_router(mantri_webcity_mis.router)
app.include_router(config.router)
app.include_router(accounts.router)
app.include_router(categories.router)
app.include_router(campaigns.router)
app.include_router(search_terms.router)
app.include_router(negatives.router)
app.include_router(optimizations.router)
app.include_router(logs.router)
app.include_router(chat.router)
app.include_router(auth.router)
app.include_router(exotel.router)
app.include_router(reports.router)
app.include_router(audits.router)
from backend.routes import whatsapp_scheduler
from backend.routes import wa_dsu
app.include_router(wa_dsu.router)
from backend.services import wa_recurring
app.include_router(whatsapp_scheduler.router)
app.include_router(notifications.router)
app.include_router(oauth.router)
app.include_router(crm.router)
app.include_router(dsu_report.router)
app.include_router(dsi_report.router)
app.include_router(revenueops.router)
app.include_router(billing_desk_router)
app.include_router(mantri.router)
app.include_router(mis_mantri.router)
app.include_router(salesforce_mantri.router)
app.include_router(voice.router)
app.include_router(activity_log.router)
app.include_router(crashclub.router)
app.include_router(adguard.router)
app.include_router(adguard_support.router)
app.include_router(sakha.router)
app.include_router(mini_robos.router)
app.include_router(adguard_v1.router)
app.include_router(billing.router)



import threading

@app.on_event("startup")
def on_startup():
    app.state.billing_ready = False
    try:
        init_db()
        from backend.db.database import engine, get_active_db, DATABASE_URL
        from sqlalchemy import text
        if DATABASE_URL and get_active_db() == "sqlite":
            raise RuntimeError("Configured database unavailable, declining billing traffic")
        with engine.connect() as conn:
            conn.execute(text(
                "SELECT c.id, i.id, p.id, a.company, s.prefix, b.snapshot, r.request_id "
                "FROM rev_clients c, rev_invoices i, rev_payments p, rev_billing_companies a, "
                "rev_issuer_profiles s, rev_invoice_issues b, rev_billing_receipts r WHERE 1=0"
            ))
        app.state.billing_ready = True
    except Exception as e:
        logger.error(f"Failed to init DB on startup: {e}")
        if os.getenv("RAILWAY_GIT_COMMIT_SHA"):
            return
    try:
        threading.Thread(target=start_scheduler, daemon=True).start()
    except Exception as e:
        logger.error(f"Failed to start scheduler thread: {e}")

@app.on_event("shutdown")
def on_shutdown():
    try:
        stop_scheduler()
    except Exception as e:
        logger.warning(f"Error stopping scheduler: {e}")


@app.get("/health")
def health_check():
    if os.getenv("RAILWAY_GIT_COMMIT_SHA") and not getattr(app.state, "billing_ready", False):
        return JSONResponse({"status":"not ready"}, status_code=503)
    return {
        "status": "ok",
        "port": os.getenv("PORT", "8000"),
        "deploy_sha": os.getenv("RAILWAY_GIT_COMMIT_SHA") or None,
    }


@app.get("/health/db")
def health_db(user=Depends(auth.get_current_user)):
    if user is None or user.role not in ("admin", "superadmin"):
        return {"status": "ok"}
    """Diagnostic: which DB is active and whether DSU/DSI credentials exist there."""
    from backend.db.database import get_active_db, engine, DB_PATH
    from sqlalchemy import text as _text

    info = {
        "active_db": get_active_db(),
        "database_url_set": bool(os.getenv("DATABASE_URL")),
        "database_url_host": None,
        "sqlite_path": DB_PATH,
        "accounts": [],
    }
    try:
        import backend.db.database as _dbm
        info["pg_driver"] = _dbm._pg_driver_name
        info["pg_driver_error"] = bool(_dbm._pg_driver_error)
    except Exception:
        pass
    try:
        from urllib.parse import urlparse
        u = urlparse(os.getenv("DATABASE_URL") or "")
        info["database_url_host"] = u.hostname
        info["database_url_port"] = u.port
    except Exception:
        pass
    try:
        with engine.connect() as conn:
            rows = conn.execute(_text(
                "SELECT id, name, (google_credentials IS NOT NULL) AS has_gcreds, (lsq_access_key IS NOT NULL) AS has_lsq FROM accounts ORDER BY id"
            )).fetchall()
            info["accounts"] = [
                {"id": r[0], "name": r[1], "has_google_credentials": bool(r[2]), "has_lsq_key": bool(r[3])}
                for r in rows
            ]
    except Exception as e:
        info["accounts_error"] = type(e).__name__
    return info


@app.get("/india_states.js")
def get_india_states_js():
    frontend_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "frontend")
    js_path = os.path.join(frontend_dir, "india_states.js")
    if os.path.exists(js_path):
        return FileResponse(js_path, media_type="application/javascript")
    return JSONResponse(status_code=404, content={"detail": "india_states.js not found"})


@app.get("/favicon.ico")
def get_favicon():
    frontend_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "frontend")
    favicon_path = os.path.join(frontend_dir, "favicon.ico")
    if os.path.exists(favicon_path):
        return FileResponse(favicon_path)
    # Return a 1x1 transparent GIF if no favicon exists to avoid 404 noise
    return HTMLResponse(content=b"GIF89a\x01\x00\x01\x00\x80\x00\x00\xff\xff\xff\x00\x00\x00!\xf9\x04\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;", media_type="image/gif")


@app.get("/", response_class=HTMLResponse)
def get_landing(request: Request):
    frontend_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "frontend")
    html_path = os.path.join(frontend_dir, "landing.html")
    if os.path.exists(html_path):
        with open(html_path, "r", encoding="utf-8") as f:
            return HTMLResponse(content=f.read())
    return HTMLResponse(content="<h1>ChlearSakhaaOps AI landing page not found.</h1>")


@app.get("/adpulse", response_class=HTMLResponse)
def get_ui(request: Request):
    frontend_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "frontend")
    html_path = os.path.join(frontend_dir, "index.html")
    if os.path.exists(html_path):
        with open(html_path, "r", encoding="utf-8") as f:
            return HTMLResponse(content=f.read())
    return HTMLResponse(content="<h1>AdPulse UI not found.</h1>")


@app.get("/wa-scheduler")
def get_wa_scheduler():
    frontend = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "frontend")
    return FileResponse(os.path.join(frontend, "wa-scheduler.html"), headers={"Cache-Control":"no-store"})


@app.get("/insightdesk", response_class=HTMLResponse)
def get_mis_ui(request: Request):
    frontend_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "frontend")
    html_path = os.path.join(frontend_dir, "mis.html")
    if os.path.exists(html_path):
        with open(html_path, "r", encoding="utf-8") as f:
            return HTMLResponse(content=f.read())
    return HTMLResponse(content="<h1>InsightDesk UI not found.</h1>")


@app.get("/revenueops", response_class=HTMLResponse)
def get_revenueops_ui(request: Request):
    frontend_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "frontend")
    page = "revenueops.html" if request.query_params.get("classic") == "1" else "billing.html"
    html_path = os.path.join(frontend_dir, page)
    if os.path.exists(html_path):
        with open(html_path, "r", encoding="utf-8") as f:
            return HTMLResponse(content=f.read())
    return HTMLResponse(content="<h1>RevenueOps UI not found.</h1>")


@app.get("/sakha", response_class=HTMLResponse)
@app.get("/sakha/{slug}", response_class=HTMLResponse)
def get_sakha_ui():
    frontend_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "frontend")
    with open(os.path.join(frontend_dir, "sakha.html"), "r", encoding="utf-8") as page:
        return HTMLResponse(content=page.read())


@app.get("/mini-robos", response_class=HTMLResponse)
@app.get("/mini-robos/{slug}", response_class=HTMLResponse)
@app.get("/auto-agents", response_class=HTMLResponse)
@app.get("/auto-agents/{slug}", response_class=HTMLResponse)
def get_mini_robos_ui():
    frontend_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "frontend")
    with open(os.path.join(frontend_dir, "mini_robos.html"), encoding="utf-8") as page:
        return HTMLResponse(content=page.read())


@app.get("/adguard", response_class=HTMLResponse)
def get_adguard_ui(request: Request):
    frontend_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "frontend")
    html_path = os.path.join(frontend_dir, "adguard.html")
    if os.path.exists(html_path):
        with open(html_path, "r", encoding="utf-8") as f:
            return HTMLResponse(content=f.read())
    return HTMLResponse(content="<h1>AdGuard UI not found.</h1>")


@app.get("/adguard-landing", response_class=HTMLResponse)
@app.get("/adguard/landing", response_class=HTMLResponse)
def get_adguard_landing(request: Request):
    frontend_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "frontend")
    html_path = os.path.join(frontend_dir, "adguard_landing.html")
    if os.path.exists(html_path):
        with open(html_path, "r", encoding="utf-8") as f:
            return HTMLResponse(content=f.read())
    return HTMLResponse(content="<h1>AdGuard Landing Page not found.</h1>")


@app.get("/adguard-admin-login", response_class=HTMLResponse)
def get_adguard_admin_login(request: Request):
    frontend_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "frontend")
    html_path = os.path.join(frontend_dir, "adguard_admin_login.html")
    if os.path.exists(html_path):
        with open(html_path, "r", encoding="utf-8") as f:
            return HTMLResponse(content=f.read())
    return HTMLResponse(content="<h1>AdGuard Admin Login not found.</h1>")


@app.get("/adguard/login", response_class=HTMLResponse)
@app.get("/adguard-login", response_class=HTMLResponse)
def get_adguard_customer_login(request: Request):
    frontend_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "frontend")
    html_path = os.path.join(frontend_dir, "adguard_login.html")
    if os.path.exists(html_path):
        with open(html_path, "r", encoding="utf-8") as f:
            return HTMLResponse(content=f.read())
    return HTMLResponse(content="<h1>AdGuard Customer Login not found.</h1>")


@app.get("/adguard-workspace", response_class=HTMLResponse)
def get_adguard_workspace(request: Request):
    frontend_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "frontend")
    html_path = os.path.join(frontend_dir, "adguard_workspace.html")
    if os.path.exists(html_path):
        with open(html_path, "r", encoding="utf-8") as f:
            return HTMLResponse(content=f.read())
    return HTMLResponse(content="<h1>AdGuard Workspace Page not found.</h1>")


@app.get("/adguard/academy", response_class=HTMLResponse)
def get_adguard_academy(request: Request):
    frontend_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "frontend")
    html_path = os.path.join(frontend_dir, "adguard_academy.html")
    if os.path.exists(html_path):
        with open(html_path, "r", encoding="utf-8") as f:
            return HTMLResponse(content=f.read())
    return HTMLResponse(content="<h1>AdGuard Academy not found.</h1>")


@app.get("/adguard/setup-guide", response_class=HTMLResponse)
def get_adguard_setup_guide(request: Request):
    frontend_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "frontend")
    html_path = os.path.join(frontend_dir, "adguard_setup_guide.html")
    if os.path.exists(html_path):
        with open(html_path, "r", encoding="utf-8") as f:
            return HTMLResponse(content=f.read())
    return HTMLResponse(content="<h1>AdGuard Setup Guide not found.</h1>")


@app.get("/integrations", response_class=HTMLResponse)
def get_integrations_ui(request: Request):
    frontend_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "frontend")
    html_path = os.path.join(frontend_dir, "integrations.html")
    if os.path.exists(html_path):
        with open(html_path, "r", encoding="utf-8") as f:
            return HTMLResponse(content=f.read())
    return HTMLResponse(content="<h1>Integrations UI not found.</h1>")


@app.get("/onboard", response_class=HTMLResponse)
@app.get("/onboard.html", response_class=HTMLResponse)
def get_onboard_ui(request: Request):
    frontend_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "frontend")
    html_path = os.path.join(frontend_dir, "onboard.html")
    if os.path.exists(html_path):
        with open(html_path, "r", encoding="utf-8") as f:
            return HTMLResponse(content=f.read())
    return HTMLResponse(content="<h1>Onboarding UI not found.</h1>")


@app.get("/verify", response_class=HTMLResponse)
@app.get("/verify.html", response_class=HTMLResponse)
def get_verify_ui(request: Request):
    frontend_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "frontend")
    html_path = os.path.join(frontend_dir, "verify.html")
    if os.path.exists(html_path):
        with open(html_path, "r", encoding="utf-8") as f:
            return HTMLResponse(content=f.read())
    return HTMLResponse(content="<h1>Verify page not found.</h1>")


@app.get("/terms", response_class=HTMLResponse)
def get_terms(request: Request):
    return HTMLResponse(content="""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <title>Terms of Service - AdGuard</title>
    <style>body{font-family:Arial,sans-serif;max-width:800px;margin:2rem auto;padding:0 1rem;line-height:1.6;color:#333}</style>
</head>
<body>
    <h1>Terms of Service</h1>
    <p><strong>AdGuard</strong> (&ldquo;AdGuard&rdquo;, &ldquo;we&rdquo;, &ldquo;us&rdquo;) is a lead-quality protection service operated by CHLEAR (CHL Marketing Solutions Pvt. Ltd.). By creating an account, accepting these terms at sign-up, or connecting an advertising account, you agree to these terms.</p>
    <h2>1. The Service</h2>
    <p>AdGuard connects to your Google Ads and/or Meta Ads accounts (via your authorisation) to audit incoming leads, flag low-quality or fraudulent leads, exclude flagged audiences from future ad delivery, produce reports on wasted ad spend, and (where enabled and credited) perform AI voice verification calls and WhatsApp OTP step-up verification.</p>
    <h2>2. What &ldquo;Audit&rdquo; Means (Important &mdash; No Guarantee of Detection)</h2>
    <p><strong>&ldquo;Audit&rdquo; or &ldquo;lead audit&rdquo; means automated, algorithmic scoring of leads received from advertising platforms through their official APIs and webhooks. Scoring is statistical and AI-assisted &mdash; it is not a human verification of each lead, and it is not a certification.</strong> AdGuard scores, flags, blocks, and produces evidence files, but we do NOT guarantee that every fraudulent or junk lead is detected, that any particular percentage of leads is genuine, that advertising costs will be recovered or refunded by any platform, or that your campaign performance will improve. Any accuracy figures we publish (internal or marketing materials) are engineering targets, not contractual promises. Advertising-platform refunds (including Google invalid-click credits) are granted or denied by the platform at its sole discretion; AdGuard only facilitates the evidence and the claim process.</p>
    <h2>3. Plans, Quotas &amp; Fair Use</h2>
    <p>Each plan includes a defined monthly lead-audit quota (Free/Shadow: 300 leads and 14 days from activation; Starter: 1,000/month; Pro: 5,000/month; Agency: unmetered leads with up to 10 brand workspaces) and, on Pro and Agency plans, a prepaid bundle of AI call-verification credits (Pro: 300; Agency: 500). Quotas operate as hard stops: when the monthly lead quota is exhausted or a free trial expires (300 leads or 14 days, whichever occurs first), new lead intake pauses until you upgrade or the quota renews. Monthly lead quotas reset on each 30-day billing anniversary; <strong>unused monthly lead quota does not carry over</strong>.</p>
    <p>AI call-verification credits are a <strong>prepaid, non-expiring bucket</strong>: credits granted with a plan or purchased as top-ups (100/300/500 packs) remain available across renewal cycles and are consumed only when a verification call is actually completed. Call credits are non-refundable once consumed but never expire while the account is active. Accounts frozen at plan expiry keep their remaining credits for up to sixty (60) days; thereafter forfeited credits may be restored at our discretion upon reactivation.</p>
    <p>Plan connection limits (e.g., one Google Ads and one Meta Ads authorisation per workspace on Trial/Starter/Pro; additional brand workspaces only on the Agency plan) are enforced in-product. You may connect unlimited campaigns within each authorised account.</p>
    <h2>4. Your Account</h2>
    <p>You are responsible for the accuracy of your registration details and for keeping your credentials secure. One account per business entity; creating multiple accounts to repeatedly consume free-trial quotas (including via email aliases, reused phone numbers, or the same company/domain) is a material breach. We may detect, flag, suspend, or merge such accounts, and may require identity verification before restoring access.</p>
    <h2>5. Platform Authorisations</h2>
    <p>You grant AdGuard permission to access only the advertising data needed to run the service (campaigns, lead forms, audience lists). You may revoke access at any time, either from AdGuard or directly in Google / Meta account settings. Revocation stops data processing for your workspace.</p>
    <h2>6. Acceptable Use &amp; Intellectual Property</h2>
    <p>You may not use AdGuard to process data you are not legally permitted to process, to attempt unauthorised access to other workspaces, or to probe, scrape, or load-test the platform without written permission.</p>
    <p><strong>The AdGuard software, scoring models, prompt libraries, fraud-pattern rules, dashboards, and all related intellectual property are and remain the exclusive property of CHLEAR.</strong> Your subscription grants a limited, non-exclusive, non-transferable, revocable licence to use the service as-is for your own business. You must not reverse-engineer, decompile, copy, resell, or use the service to build a competing product or service. Any breach of this clause causes irreparable harm; in addition to damages, we may seek injunctive relief, and you agree to cease unauthorised use immediately on notice.</p>
    <h2>7. Automated Actions</h2>
    <p>Where you enable Money Shield automated protections (campaign pausing, exclusion syncing) or pre-submit interception, AdGuard may take actions in your connected ad accounts or on your landing pages on your behalf. You can disable automation at any time in Settings. You accept that automated pausing and blocking may occasionally act on leads or campaigns that a human would have kept, and that detection thresholds are configurable by you.</p>
    <h2>8. Beta Service &amp; Availability</h2>
    <p>AdGuard is currently provided in BETA. Features, thresholds, copy, and plan structures may change without notice during beta. Until the public launch date, no uptime or support SLA applies, and the service may be temporarily unavailable for maintenance. We will always export or preserve your historical lead data on request during and after beta (30-day export window after any termination).</p>
    <h2>9. Billing &amp; Plans</h2>
    <p>Paid plans are prepaid monthly and billed per the pricing shown at sign-up (exclusive of GST). Plan upgrades take effect immediately; downgrades apply at the next renewal. Call-credit top-up packs are billed when purchased. AI verification beyond plan inclusions is billed only via prepaid packs; we do not surprise-bill per-call. Except as required by law, fees already consumed (including consumed call credits) are non-refundable; unused complete months on annual arrangements, if any, are handled case-by-case â€” contact us below.</p>
    <h2>10. Data Protection &amp; Your Leads</h2>
    <p>Lead data (including your prospective customers&rsquo; names, phones, and emails) is processed solely to provide the service, is stored per-workspace with access restricted to you and (where applicable) administrators acting in a support capacity, and is encrypted in transit and at rest where feasible. You remain the controller of your lead data; we act as a processor. On termination you may export your data for 30 days, after which it is deleted. We never sell lead data and never share it beyond the platforms and CRMs you authorise.</p>
    <h2>11. Disclaimer of Warranties</h2>
    <p>AdGuard provides lead-scoring based on heuristics, platform data, and AI models. Scores, verdicts, and evidence files are informational; we do not guarantee that every flagged lead is junk or that every passed lead is genuine, and we are not liable for advertising spend outcomes, platform decisions, or sales results.</p>
    <h2>12. Limitation of Liability</h2>
    <p>To the maximum extent permitted by law, our aggregate liability for any claim arising from or relating to the service is limited to the subscription fees you paid us in the three (3) months preceding the claim. In no event are we liable for indirect, incidental, or consequential damages, including lost profits, lost leads, wasted ad spend outside the fees paid to us, or missed business opportunities.</p>
    <h2>13. Termination &amp; Suspension</h2>
    <p>You may stop using AdGuard and delete your account at any time. We may suspend or terminate accounts that violate these terms, abuse free trials, attack or probe the platform, or breach applicable law â€” with notice where practicable, and immediately where abuse or security risk is involved.</p>
    <h2>14. Governing Law</h2>
    <p>These terms are governed by the laws of India, with courts in Bengaluru, Karnataka having exclusive jurisdiction.</p>
    <h2>15. Contact</h2>
    <p>Questions: <a href="mailto:shekhar.chlear@gmail.com">shekhar.chlear@gmail.com</a> Â· Customer Care: 80509 97977</p>
    <p style="margin-top:2rem;color:#666;font-size:0.9rem;">Version 2.0 â€” Last updated: October 2026</p>
</body>
</html>""")


@app.get("/privacy", response_class=HTMLResponse)
def get_privacy(request: Request):
    return HTMLResponse(content="""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <title>Privacy Policy - AdGuard</title>
    <style>body{font-family:Arial,sans-serif;max-width:800px;margin:2rem auto;padding:0 1rem;line-height:1.6;color:#333}</style>
</head>
<body>
    <h1>Privacy Policy</h1>
    <p><strong>AdGuard</strong> by CHLEAR (&ldquo;we&rdquo;, &ldquo;us&rdquo;, or &ldquo;our&rdquo;) operates the AdGuard advertising lead protection platform.</p>
    <h2>1. Information We Collect</h2>
    <p>We collect information you provide when registering an account, connecting advertising accounts (Google Ads, Meta Ads), and configuring integrations. This may include account IDs, OAuth tokens, campaign metrics, and CRM data.</p>
    <h2>2. How We Use Information</h2>
    <p>We use the information to provide optimisation recommendations, reports, dashboards, notifications, and to keep connected accounts synchronised. For AdGuard workspaces, this includes scoring incoming leads for quality, flagging suspected junk/fraudulent leads, and pushing flagged audiences to your connected ad platforms (Google Customer Match, Meta Custom Audiences) as exclusions â€” only within accounts you have authorised.</p>
    <h2>3. Data Sharing</h2>
    <p>We do not sell personal information. Data is shared only with the advertising platforms and CRM systems you authorise (Google, Meta, LeadSquared, Salesforce, HubSpot, Zoho, etc.).</p>
    <h2>4. Data Security</h2>
    <p>OAuth tokens and credentials are encrypted at rest. Access to the platform is protected by authentication and authorisation controls.</p>
    <h2>5. Your Rights</h2>
    <p>You may disconnect advertising accounts, delete your account, or contact us to request data deletion.</p>
    <h2>6. Changes</h2>
    <p>We may update this policy. Continued use after changes constitutes acceptance.</p>
    <h2>7. Contact</h2>
    <p>For privacy questions, contact <a href="mailto:shekhar.chlear@gmail.com">shekhar.chlear@gmail.com</a>.</p>
    <p style="margin-top:2rem;color:#666;font-size:0.9rem;">Last updated: September 2026</p>
</body>
</html>""")


if __name__ == "__main__":
    import uvicorn
    host = os.getenv("HOST", "0.0.0.0")
    port = int(os.getenv("PORT", 8000))
    uvicorn.run("app:app", host=host, port=port, reload=True)
