"""
JWT-based authentication + user management for AdOptima.

Roles:
  - superadmin: full access + can manage users
  - admin: full access, cannot manage users
  - user (BM) and newuser (User): only sees assigned accounts
"""
import os
import secrets
import re
import logging
import threading
from datetime import datetime, timedelta
from typing import Optional, List
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from pydantic import BaseModel
from passlib.context import CryptContext
from jose import JWTError, jwt
from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.services.activity_log import log_activity
from backend.db.database import get_db
from backend.db.models import User, UserAccountAssignment, Account, AppSetting, AdGuardAccount
from backend.services.onboarding_email import send_onboarding_email
from backend.services.gmail_api import build_authorization_url, exchange_code_for_token

logger = logging.getLogger("AdOptima")

router = APIRouter(prefix="/api/auth", tags=["auth"])

SECRET_KEY = os.getenv("ADOPTIMA_JWT_SECRET") or secrets.token_urlsafe(48)
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_DAYS = 7
ONBOARDING_TOKEN_EXPIRE_HOURS = 72

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/login", auto_error=False)


class SubscriberRegisterRequest(BaseModel):
    full_name: str
    email: str
    phone: Optional[str] = None
    company_name: Optional[str] = None
    password: str
    plan: Optional[str] = "trial"


class SubscriberSignupRequest(BaseModel):
    full_name: str
    email: str
    phone: Optional[str] = None
    company_name: Optional[str] = None
    country: Optional[str] = "India"
    industry: Optional[str] = None
    channels: Optional[str] = None  # both | meta | google | other
    monthly_ad_spend_band: Optional[str] = None  # 1|2|3|4 (local-currency band)
    currency: Optional[str] = None  # symbol captured at signup
    selected_plan: Optional[str] = None  # starter | pro | agency (paid plan chosen on landing; trial when blank)
    demo_request: Optional[bool] = False
    tos_accepted: Optional[bool] = False  # mandatory ToS acceptance (v2.0) at signup


class OnboardRequest(BaseModel):
    full_name: str
    email: str
    mobile: str
    password: str


class UserCreateRequest(BaseModel):
    full_name: str
    email: str
    mobile: Optional[str] = None
    role: str = "user"  # superadmin, admin, user (BM), or newuser (User)
    assigned_account_ids: List[int] = []
    access_adpulse: bool = True
    access_insightdesk: bool = False
    access_revenueops: bool = False
    access_audit_review: bool = False
    access_adguard: bool = False
    access_sakha: bool = False
    access_mini_robos: bool = False
    edit_mini_robos: bool = False


class UserUpdateRequest(BaseModel):
    full_name: Optional[str] = None
    email: Optional[str] = None
    mobile: Optional[str] = None
    role: Optional[str] = None
    rev_role: Optional[str] = None
    is_active: Optional[bool] = None
    assigned_account_ids: Optional[List[int]] = None
    access_adpulse: Optional[bool] = None
    access_insightdesk: Optional[bool] = None
    access_revenueops: Optional[bool] = None
    access_audit_review: Optional[bool] = None
    access_adguard: Optional[bool] = None
    access_sakha: Optional[bool] = None
    access_mini_robos: Optional[bool] = None
    edit_mini_robos: Optional[bool] = None


class SetPasswordRequest(BaseModel):
    password: str
    tos_accepted: Optional[bool] = False  # ToS v2.0 acceptance at activation


class TokenResponse(BaseModel):
    access_token: str
    token_type: str
    user: dict


def verify_password(plain_password, hashed_password):
    return pwd_context.verify(plain_password, hashed_password)


def get_password_hash(password):
    return pwd_context.hash(password)


def create_access_token(data: dict, expires_delta: Optional[timedelta] = None):
    to_encode = data.copy()
    expire = datetime.utcnow() + (expires_delta or timedelta(days=ACCESS_TOKEN_EXPIRE_DAYS))
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)


def get_current_user(token: str = Depends(oauth2_scheme), db: Session = Depends(get_db)) -> Optional[User]:
    if not token:
        return None
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        email: str = payload.get("sub")
        if email is None:
            return None
    except JWTError:
        return None
    return db.query(User).filter(User.email == email, User.is_active == True).first()


def require_user(user: Optional[User]) -> User:
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


def get_current_user_required(user: User = Depends(get_current_user)) -> User:
    return require_user(user)


def require_roles(*roles: str, detail: str = "Insufficient role"):
    def check_roles(user: User = Depends(get_current_user_required)) -> User:
        if user.role not in roles:
            raise HTTPException(status_code=403, detail=detail)
        return user

    return check_roles


require_superadmin = require_roles("superadmin", detail="Super Admin access required")
require_admin_or_superadmin = require_roles("admin", "superadmin", detail="Admin access required")


def _sync_account_assignments(user: User, account_ids: List[int], db: Session):
    db.query(UserAccountAssignment).filter(UserAccountAssignment.user_id == user.id).delete()
    for aid in account_ids:
        if db.query(Account).filter(Account.id == aid).first():
            db.add(UserAccountAssignment(user_id=user.id, account_id=aid))
    db.commit()


# ============================================================
# ONBOARDING (first user)
# ============================================================
@router.get("/onboarding-required")
def onboarding_required(db: Session = Depends(get_db)):
    """Returns true if no users exist yet — frontend shows onboarding screen."""
    count = db.query(User).count()
    return {"onboarding_required": count == 0}


@router.post("/onboard")
def onboard_first_user(req: OnboardRequest, db: Session = Depends(get_db)):
    """Create the first Super Admin. Only works if no users exist."""
    # Serialize this check with inserts from another onboarding or signup request.
    dialect = db.get_bind().dialect.name
    if dialect == "postgresql":
        db.execute(text("LOCK TABLE users IN SHARE ROW EXCLUSIVE MODE"))
    elif dialect == "sqlite":
        db.execute(text("BEGIN IMMEDIATE"))
    if db.query(User).first() is not None:
        raise HTTPException(status_code=400, detail="Onboarding already complete. Please login.")
    existing = db.query(User).filter(User.email == req.email).first()
    if existing:
        raise HTTPException(status_code=400, detail="Email already registered")
    user = User(
        email=req.email,
        hashed_password=get_password_hash(req.password),
        full_name=req.full_name,
        mobile=req.mobile,
        role="superadmin",
        access_adpulse=True,
        access_insightdesk=True,
        access_revenueops=True,
        access_adguard=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    access_token = create_access_token(data={"sub": user.email, "role": user.role})
    return {"access_token": access_token, "token_type": "bearer", "user": user.to_dict()}


# ============================================================
# SUBSCRIBER SELF-REGISTRATION (AdGuard)
# ============================================================
ADGUARD_INDUSTRIES = [
    "Hospitality", "NGO & Social Enterprises", "Food & Beverage", "Travel",
    "FMCG", "Education", "Marketing & Advertising", "Real Estate", "Healthcare",
    "Logistics", "HR & Recruitment", "BFSI & NBFC", "Manufacturing", "IT services",
    "Hyperlocal", "E-Commerce", "Marketplaces", "Others",
]
ADGUARD_SUPPORT_EMAIL = "support@chlear.in"
ADGUARD_CARE_NUMBER = "8050977977"


@router.post("/signup-subscriber")
def signup_subscriber(req: SubscriberSignupRequest, request: Request, db: Session = Depends(get_db)):
    """Public self-serve signup: creates a PENDING account and emails a Verify & Set Password link."""
    clean_email = req.email.strip().lower()
    if not clean_email or "@" not in clean_email:
        raise HTTPException(status_code=400, detail="A valid email address is required")
    if not req.full_name or not req.full_name.strip():
        raise HTTPException(status_code=400, detail="Full name is required")

    existing_user = db.query(User).filter(User.email == clean_email).first()
    if existing_user:
        if existing_user.is_active and existing_user.onboarding_completed:
            raise HTTPException(status_code=400, detail="An account with this email already exists. Please sign in.")
        # Pending (unverified) user re-signing up: refresh token + resend email
        user = existing_user
    else:
        user = User(email=clean_email, hashed_password=get_password_hash(secrets.token_urlsafe(16)),
                    full_name=req.full_name.strip(), mobile=(req.phone or "").strip(), role="user",
                    access_adguard=True, is_active=True)

    # Mandatory ToS acceptance at signup (v2.0)
    TOS_VERSION = "2.0"
    if not req.tos_accepted:
        raise HTTPException(status_code=400, detail="You must accept the Terms of Service to continue.")
    user.tos_accepted_version = TOS_VERSION
    user.tos_accepted_at = datetime.utcnow()

    # Signup abuse guard: repeat phone / similar company from different emails = free-trial farming.
    # Never blocks a genuine signup — just flags for admin review + logs the pattern.
    abuse_hit = None
    try:
        phone_digits = "".join(ch for ch in (req.phone or "") if ch.isdigit())
        if len(phone_digits) >= 8:
            dup_phone = db.query(User).filter(User.mobile.ilike(f"%{phone_digits[-10:]}%"), User.email != clean_email).count()
            if dup_phone >= 2:
                abuse_hit = f"phone_pattern:{phone_digits[-10:]} ({dup_phone} prior accounts)"
        if req.company_name and req.company_name.strip():
            key = req.company_name.strip().lower()[:25]
            dup_company = db.query(User).filter(User.full_name.ilike(f"%{key}%"), User.email != clean_email).count()
            if dup_company >= 2 and not abuse_hit:
                abuse_hit = f"company_pattern:{key} ({dup_company} prior accounts)"
    except Exception as _ae:
        logger.warning(f"signup abuse guard check failed: {_ae}")
    if abuse_hit:
        logger.warning(f"[AdGuard] SIGNUP ABUSE FLAG: {clean_email} -> {abuse_hit}")
        try:
            extra_flag = {"time": datetime.utcnow().isoformat(), "action": "signup_abuse_flag", "detail": {"pattern": abuse_hit}}
            actions = []
            try:
                actions = _json.loads(ws.shield_actions) if ws.shield_actions else []
            except Exception:
                actions = []
            actions.append(extra_flag)
            ws.shield_actions = _json.dumps(actions)
        except Exception:
            pass

    import secrets as _secrets
    from datetime import timedelta
    verify_token = _secrets.token_urlsafe(32)
    user.onboarding_token = verify_token
    user.onboarding_token_expires_at = datetime.utcnow() + timedelta(minutes=60)

    if not user.id:
        db.add(user)
    db.commit()
    db.refresh(user)

    # Provision/find workspace. Payment is bypassed in beta/test mode: a paid plan
    # chosen on the landing page is applied immediately (Razorpay goes live later).
    from backend.routes.adguard import PLAN_LIMITS
    selected_plan = (req.selected_plan or "").strip().lower()
    if selected_plan not in ("", "trial", "starter", "pro", "agency", "custom"):
        selected_plan = ""
    effective_plan = selected_plan or "trial"
    plan_limits = PLAN_LIMITS.get(effective_plan, PLAN_LIMITS["trial"])
    ws = db.query(AdGuardAccount).filter(AdGuardAccount.owner_email == clean_email).first()
    display_title = (req.company_name or "").strip() or f"{user.full_name}'s Workspace"
    if not ws:
        ws = AdGuardAccount(
            owner_email=clean_email,
            display_name=display_title,
            plan=effective_plan, lead_quota=plan_limits["lead_quota"],
            verification_threshold=70, auto_push_enabled=True,
            shield_enabled=True, shield_junk_threshold=40, shield_min_leads=50,
            signup_source="demo_request" if req.demo_request else "self_serve",
            is_beta=True,  # beta accounts stay separate from admin-created paid subscribers
        )
        db.add(ws)
    else:
        if req.company_name and req.company_name.strip():
            ws.display_name = display_title
        # Re-signup with an explicit paid plan upgrades the pending workspace too
        if selected_plan:
            ws.plan = effective_plan
            ws.lead_quota = plan_limits["lead_quota"]
    ws.phone = (req.phone or "").strip() or ws.phone
    ws.industry = (req.industry or "").strip() or ws.industry
    ws.company_name = (req.company_name or "").strip() or ws.company_name
    # Capture marketing-qualifier fields (append-safe into shield_actions JSON log)
    try:
        import json as _json
        extra = {
            "signup_channels": req.channels or "",
            "signup_spend_band": req.monthly_ad_spend_band or "",
            "signup_currency": req.currency or "",
            "signup_country": req.country or "",
            "signup_plan": effective_plan,
            "payment_bypassed": bool(selected_plan),
            "demo_request": bool(req.demo_request),
        }
        existing_actions = []
        try:
            existing_actions = _json.loads(ws.shield_actions) if ws.shield_actions else []
        except Exception:
            existing_actions = []
        existing_actions.append({"time": datetime.utcnow().isoformat(), "action": "signup_meta", "detail": extra})
        ws.shield_actions = _json.dumps(existing_actions)
    except Exception:
        pass
    db.commit()

    from backend.services.onboarding_email import send_adguard_verify_email, send_adguard_demo_lead_alert
    base_url = os.getenv("ADOPTIMA_PUBLIC_BASE_URL", "") or str(request.base_url).rstrip("/")
    verify_link = f"{base_url}/verify?token={verify_token}"
    send_result = {"sent": False, "error": "pending"}
    try:
        send_result = send_adguard_verify_email(
            recipient_email=clean_email,
            full_name=req.full_name.strip(),
            verify_link=verify_link,
            timeout=30,
        )
    except Exception as e:
        logger.exception(f"AdGuard verify email crash for {clean_email}: {e}")
        send_result = {"sent": False, "error": str(e)}

    # Demo request → INSTANT alert email to owner (fire-and-forget)
    if req.demo_request:
        threading.Thread(
            target=_demo_lead_alert_worker,
            args=(req.model_dump(), verify_link),
            daemon=True,
        ).start()

    log_activity(
        module="AdGuard", action="Signup Started",
        description=f"Self-serve signup {clean_email} (industry={req.industry or '-'}, company={display_title})",
        user_id=user.id, user_name=user.full_name, db=db,
    )
    return {
        "status": "ok",
        "email": clean_email,
        "verify_link": verify_link if not send_result.get("sent") else None,
        "email_sent": bool(send_result.get("sent")),
        "email_error": send_result.get("error"),
        "message": "Verify & Set Password link emailed. It expires in 60 minutes." if send_result.get("sent")
                   else "Account created but email failed - share the verify link manually.",
    }


# ============================================================
# LOGIN
# ============================================================
@router.post("/login", response_model=TokenResponse)
def login(form_data: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == form_data.username).first()
    if not user or not verify_password(form_data.password, user.hashed_password):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")
    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Account disabled")
    access_token = create_access_token(data={"sub": user.email, "role": user.role})
    # First login after activation → Welcome email (fire-and-forget)
    _send_adguard_welcome_email_bg(user)
    log_activity(
        module="System",
        action="Login",
        description=f"User {user.full_name or user.email} logged in",
        user_id=user.id,
        user_name=user.full_name or user.email,
        db=db,
    )
    return {"access_token": access_token, "token_type": "bearer", "user": user.to_dict()}


def _send_adguard_welcome_email_bg(user):
    """Email #3 of the signup journey: welcome + getting-started toolkit after first login.

    AdGuard subscribers only (role=user + access_adguard), exactly once per user
    (welcome_email_sent flag). Admins/staff logins must NOT receive it.
    """
    try:
        if user.role != "user" or not user.access_adguard:
            return
        if getattr(user, "welcome_email_sent", False):
            return
        ws = None
        try:
            db_tmp = next(get_db())
            ws = db_tmp.query(AdGuardAccount).filter(AdGuardAccount.owner_email == user.email).first()
        except Exception:
            ws = None
        if ws is None:
            return
        from backend.services.onboarding_email import send_adguard_welcome_aboard
        threading.Thread(
            target=_welcome_email_worker,
            args=(user.email, user.full_name or user.email, bool(ws and ws.plan == "trial"), user.id),
            daemon=True,
        ).start()
    except Exception as e:
        logger.warning(f"Welcome email trigger failed for {user.email}: {e}")


def _welcome_email_worker(email, name, is_trial, user_id=None):
    try:
        from backend.services.onboarding_email import send_adguard_welcome_aboard
        result = send_adguard_welcome_aboard(recipient_email=email, full_name=name, is_trial=is_trial, timeout=30)
        logger.info(f"AdGuard welcome aboard email to {email}: sent={result.get('sent')} err={result.get('error')}")
        if result.get("sent") and user_id:
            try:
                db_tmp = next(get_db())
                db_tmp.query(User).filter(User.id == user_id).update({"welcome_email_sent": True})
                db_tmp.commit()
            except Exception as e:
                logger.warning(f"welcome_email_sent flag update failed for user {user_id}: {e}")
    except Exception as e:
        logger.warning(f"Welcome aboard worker failed for {email}: {e}")


@router.get("/me", response_model=dict)
def me(user: User = Depends(get_current_user_required)):
    data = user.to_dict()
    # For legacy users created before onboarding flow, treat active+completed as fully onboarded.
    if not hasattr(user, "onboarding_completed") or user.onboarding_completed is None:
        data["onboarding_completed"] = user.is_active
    data["tos_pending"] = not bool(user.tos_accepted_version)
    return data


class TosAcceptRequest(BaseModel):
    version: str = "2.0"


@router.post("/accept-tos")
def accept_tos(req: TosAcceptRequest, db: Session = Depends(get_db), user: User = Depends(get_current_user_required)):
    """Record the subscriber's explicit ToS acceptance (grandfathered users prompted on login)."""
    user.tos_accepted_version = (req.version or "2.0")[:20]
    user.tos_accepted_at = datetime.utcnow()
    db.commit()
    return {"status": "ok", "tos_accepted_version": user.tos_accepted_version}


# ============================================================
# USER MANAGEMENT (Super Admin or Admin)
# ============================================================
@router.get("/users")
def list_users(db: Session = Depends(get_db), current_user: User = Depends(require_admin_or_superadmin)):
    users = db.query(User).order_by(User.created_at).all()
    return [u.to_dict() for u in users]


@router.post("/users")
def create_user(req: UserCreateRequest, request: Request, db: Session = Depends(get_db), current_user: User = Depends(require_admin_or_superadmin)):
    existing = db.query(User).filter(User.email == req.email).first()
    if existing:
        raise HTTPException(status_code=400, detail="Email already registered")
    if req.role not in ("superadmin", "admin", "user", "newuser"):
        raise HTTPException(status_code=400, detail="Role must be 'superadmin', 'admin', 'user', or 'newuser'")
    # Only superadmin can create another superadmin
    if req.role == "superadmin" and current_user.role != "superadmin":
        raise HTTPException(status_code=403, detail="Only Super Admin can create superadmin users")

    if req.edit_mini_robos and current_user.role != "superadmin":
        raise HTTPException(403, "Only Super Admin can grant Auto Agents edit access")

    token = secrets.token_urlsafe(32)
    token_expires = datetime.utcnow() + timedelta(hours=ONBOARDING_TOKEN_EXPIRE_HOURS)

    user = User(
        email=req.email,
        hashed_password=get_password_hash(secrets.token_urlsafe(16)),  # random temp password
        full_name=req.full_name,
        mobile=req.mobile,
        role=req.role,
        access_adpulse=req.access_adpulse,
        access_insightdesk=req.access_insightdesk,
        access_revenueops=req.access_revenueops,
        access_audit_review=req.access_audit_review,
        access_adguard=req.access_adguard,
        access_sakha=req.access_sakha,
        access_mini_robos=req.access_mini_robos,
        edit_mini_robos=req.edit_mini_robos,
        onboarding_token=token,
        onboarding_token_expires_at=token_expires,
        onboarding_completed=False,
        is_active=False,
    )
    db.add(user)
    db.flush()
    if req.role == "user" and req.assigned_account_ids:
        _sync_account_assignments(user, req.assigned_account_ids, db)
    if req.role == "newuser" and req.assigned_account_ids:
        _sync_account_assignments(user, req.assigned_account_ids, db)

    db.commit()  # Persist the account independently of best-effort activity logging.
    db.refresh(user)
    base_url = os.getenv("ADOPTIMA_PUBLIC_BASE_URL", "") or str(request.base_url).rstrip("/")
    setup_link = f"{base_url}/onboard.html?token={token}"

    log_activity(
        module="System",
        action="User Created",
        description=f"Created user {user.full_name or user.email} with role {user.role}",
        user_id=current_user.id,
        user_name=current_user.full_name or current_user.email,
        entity_type="user",
        entity_id=str(user.id),
        details={"role": user.role, "email": user.email},
        db=db,
    )

    # Load Gmail refresh token from DB if available
    refresh_token_setting = db.query(AppSetting).filter(AppSetting.key == "gmail_refresh_token").first()
    refresh_token = refresh_token_setting.value if refresh_token_setting else None

    # Report the actual provider outcome, not merely that a thread was started.
    try:
        result = send_onboarding_email(req.email, req.full_name, setup_link,
                                       refresh_token=refresh_token, timeout=15)
    except Exception:
        logger.exception("Onboarding email failed for user %s", user.id)
        result = {"sent": False, "error": "Email delivery failed; check the server logs."}
    return {
        "user": user.to_dict(),
        "setup_link": setup_link,
        "email_sent": bool(result.get("sent")),
        "email_status": "sent" if result.get("sent") else "failed",
        "email_error": result.get("error"),
    }


@router.post("/users/{user_id}/reset-password")
def reset_user_password(user_id: int, request: Request, db: Session = Depends(get_db), current_user: User = Depends(require_admin_or_superadmin)):
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    if user.role == "superadmin" and current_user.role != "superadmin":
        raise HTTPException(status_code=403, detail="Only Super Admin can manage superadmin users")
    pending_setup = not user.onboarding_completed
    if not pending_setup and not user.is_active:
        raise HTTPException(status_code=400, detail="Password reset requires an active account")
    token = secrets.token_urlsafe(32)
    user.onboarding_token = token
    expiry_hours = ONBOARDING_TOKEN_EXPIRE_HOURS if pending_setup else 1
    user.onboarding_token_expires_at = datetime.utcnow() + timedelta(hours=expiry_hours)
    db.commit()
    base_url = os.getenv("ADOPTIMA_PUBLIC_BASE_URL", "") or str(request.base_url).rstrip("/")
    query = f"token={token}" if pending_setup else f"reset=1&token={token}"
    reset_link = f"{base_url}/onboard.html?{query}"
    log_activity(module="System", action="Password Reset Requested",
                 description=f"Password reset requested for {user.email}",
                 user_id=current_user.id, user_name=current_user.full_name or current_user.email,
                 entity_type="user", entity_id=str(user.id), db=db)
    setting = db.query(AppSetting).filter(AppSetting.key == "gmail_refresh_token").first()
    try:
        result = send_onboarding_email(user.email, user.full_name, reset_link,
                                       refresh_token=setting.value if setting else None, timeout=15)
    except Exception:
        logger.exception("Password reset email failed for user %s", user.id)
        result = {"sent": False, "error": "Email delivery failed; check the server logs."}
    return {"reset_link": reset_link, "email_sent": bool(result.get("sent")),
            "email_error": result.get("error"), "pending_setup": pending_setup,
            "expires_in_minutes": expiry_hours * 60}


@router.get("/onboard/{token}")
def get_onboarding_user(token: str, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.onboarding_token == token).first()
    if not user or not user.onboarding_token_expires_at or user.onboarding_token_expires_at < datetime.utcnow():
        raise HTTPException(status_code=400, detail="Invalid or expired setup link")
    return {"email": user.email, "full_name": user.full_name, "role": user.role, "password_reset": bool(user.onboarding_completed)}


PASSWORD_MIN_LENGTH = 8


def _validate_strong_password(password: str) -> Optional[str]:
    """Industry-standard: 8+ chars with upper, lower, digit, special char."""
    import re as _re
    if not password or len(password) < PASSWORD_MIN_LENGTH:
        return f"Password must be at least {PASSWORD_MIN_LENGTH} characters"
    if not _re.search(r"[A-Z]", password):
        return "Password must include an uppercase letter (A-Z)"
    if not _re.search(r"[a-z]", password):
        return "Password must include a lowercase letter (a-z)"
    if not _re.search(r"[0-9]", password):
        return "Password must include a number (0-9)"
    if not _re.search(r"[^A-Za-z0-9]", password):
        return "Password must include a special character (e.g. !@#$%)"
    return None


@router.post("/onboard/{token}")
def set_onboarding_password(token: str, req: SetPasswordRequest, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.onboarding_token == token).first()
    expired = (not user) or (not user.onboarding_token_expires_at) or (user.onboarding_token_expires_at < datetime.utcnow())
    if expired:
        raise HTTPException(status_code=400, detail="Invalid or expired setup link")
    pw_error = _validate_strong_password(req.password)
    if pw_error:
        raise HTTPException(status_code=400, detail=pw_error)
    if user.onboarding_completed:
        if not user.is_active:
            raise HTTPException(status_code=400, detail="Account is inactive")
        user.hashed_password = get_password_hash(req.password)
        user.onboarding_token = None
        user.onboarding_token_expires_at = None
        db.commit()
        return {"password_reset": True}
    user.hashed_password = get_password_hash(req.password)
    user.onboarding_completed = True
    user.is_active = True
    user.onboarding_token = None
    user.onboarding_token_expires_at = None
    # Record ToS acceptance at activation (covers subscribers who signed up pre-checkbox)
    if req.tos_accepted:
        user.tos_accepted_version = "2.0"
        user.tos_accepted_at = datetime.utcnow()

    # Plan clock starts at activation (password-set), not signup.
    # Trial: 14-day expiry. Paid plans: monthly billing anniversary anchors the lead counter reset.
    # Call credits: PREPAID bucket granted once at plan activation — never expire, never reset on renewal.
    from backend.routes.adguard import PLAN_LIMITS as _PL
    is_adguard_subscriber = False
    try:
        ws_act = db.query(AdGuardAccount).filter(AdGuardAccount.owner_email == user.email).first()
        if ws_act is not None:
            is_adguard_subscriber = user.role == "user" and bool(user.access_adguard)
            now_act = datetime.utcnow()
            from backend.services.adguard_subscription import activate_workspace
            activate_workspace(ws_act, now_act, db=db)
            _plan_def = _PL.get(ws_act.plan or "trial", {})
            plan_credits = int(_plan_def.get("call_credits", 0) or 0)
            if plan_credits > 0:
                # Top-up only the shortfall so leftover credits survive re-grants/renewals
                shortfall = plan_credits - int(ws_act.call_credits_remaining or 0)
                if shortfall > 0:
                    ws_act.call_credits_remaining = int(ws_act.call_credits_remaining or 0) + shortfall
                    ws_act.call_credits_granted_total = int(ws_act.call_credits_granted_total or 0) + shortfall
    except Exception as e:
        logger.warning(f"plan clock setup failed for {user.email}: {e}")

    db.commit()
    db.refresh(user)

    # Email #2: password-set confirmation (security notice)
    threading.Thread(
        target=_password_confirmation_worker,
        args=(user.email, user.full_name or user.email, is_adguard_subscriber),
        daemon=True,
    ).start()

    # Email #3: Welcome Aboard — fires at activation (not on login), AdGuard subscribers only
    _send_adguard_welcome_email_bg(user)

    access_token = create_access_token(data={"sub": user.email, "role": user.role})
    return {"access_token": access_token, "token_type": "bearer", "user": user.to_dict()}


def _demo_lead_alert_worker(req_data: dict, verify_link: str):
    """Instant email to owner when someone books a demo — so the 15-min callback promise is kept."""
    try:
        from backend.services.onboarding_email import send_adguard_demo_lead_alert
        result = send_adguard_demo_lead_alert(lead=req_data, verify_link=verify_link, timeout=30)
        logger.info(f"Demo lead alert: sent={result.get('sent')} err={result.get('error')}")
    except Exception as e:
        logger.warning(f"Demo lead alert failed: {e}")


def _password_confirmation_worker(email, name, is_adguard_subscriber=False):
    try:
        from backend.services.onboarding_email import (
            send_adguard_password_set_confirmation, send_platform_password_set_confirmation,
        )
        sender = send_adguard_password_set_confirmation if is_adguard_subscriber else send_platform_password_set_confirmation
        result = sender(recipient_email=email, full_name=name, timeout=30)
        logger.info(f"Password confirmation email to {email}: sent={result.get('sent')} err={result.get('error')}")
    except Exception as e:
        logger.warning(f"Password confirmation worker failed for {email}: {e}")


@router.put("/users/{user_id}")
def update_user(user_id: int, req: UserUpdateRequest, db: Session = Depends(get_db), current_user: User = Depends(require_admin_or_superadmin)):
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    # Only superadmin can create/modify superadmin users
    if current_user.role != "superadmin" and (req.role == "superadmin" or user.role == "superadmin"):
        raise HTTPException(status_code=403, detail="Only Super Admin can manage superadmin users")
    if req.edit_mini_robos is not None and current_user.role != "superadmin":
        raise HTTPException(403, "Only Super Admin can change Auto Agents edit access")
    if req.full_name is not None:
        user.full_name = req.full_name
    if req.email is not None:
        user.email = req.email
    if req.mobile is not None:
        user.mobile = req.mobile
    if req.role is not None:
        if req.role not in ("superadmin", "admin", "user", "newuser"):
            raise HTTPException(status_code=400, detail="Invalid role")
        user.role = req.role
    if req.rev_role is not None:
        user.rev_role = req.rev_role
    if req.assigned_account_ids is not None:
        _sync_account_assignments(user, req.assigned_account_ids, db)
    if req.is_active is not None:
        user.is_active = req.is_active
    if req.access_adpulse is not None:
        user.access_adpulse = req.access_adpulse
    if req.access_insightdesk is not None:
        user.access_insightdesk = req.access_insightdesk
    if req.access_revenueops is not None:
        user.access_revenueops = req.access_revenueops
    if req.access_audit_review is not None:
        user.access_audit_review = req.access_audit_review
    if req.access_adguard is not None:
        user.access_adguard = req.access_adguard
    if req.access_sakha is not None:
        user.access_sakha = req.access_sakha
    if req.access_mini_robos is not None:
        user.access_mini_robos = req.access_mini_robos
    if req.edit_mini_robos is not None:
        user.edit_mini_robos = req.edit_mini_robos

    db.commit()
    db.refresh(user)
    log_activity(
        module="System",
        action="User Updated",
        description=f"Updated user {user.full_name or user.email}",
        user_id=current_user.id,
        user_name=current_user.full_name or current_user.email,
        entity_type="user",
        entity_id=str(user.id),
        details={"role": user.role, "email": user.email, "changes": req.model_dump(exclude_unset=True)},
        db=db,
    )
    return user.to_dict()


@router.delete("/users/{user_id}")
def delete_user(user_id: int, db: Session = Depends(get_db), current_user: User = Depends(require_admin_or_superadmin)):
    if current_user.id == user_id:
        raise HTTPException(status_code=400, detail="Cannot delete yourself")
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    if user.role == "superadmin" and current_user.role != "superadmin":
        raise HTTPException(status_code=403, detail="Only Super Admin can manage superadmin users")
    db.delete(user)
    db.commit()
    return {"status": "success"}


@router.get("/gmail/callback")
def gmail_callback(code: str, state: str, db: Session = Depends(get_db)):
    """OAuth callback from Google. Saves the refresh token in DB."""
    from backend.services.oauth import parse_state

    claims = parse_state(state)
    if not claims or claims.get("platform") != "gmail":
        raise HTTPException(status_code=400, detail="Invalid OAuth state")
    result = exchange_code_for_token(code=code, redirect_uri=claims["redirect_uri"])
    if result.get("error"):
        raise HTTPException(status_code=400, detail="Gmail authorization failed")
    refresh_token = result.get("refresh_token")
    if not refresh_token:
        raise HTTPException(status_code=400, detail="Google did not return a refresh token. Make sure you selected a Gmail account and approved the permission.")
    setting = db.query(AppSetting).filter(AppSetting.key == "gmail_refresh_token").first()
    if setting:
        setting.value = refresh_token
    else:
        setting = AppSetting(key="gmail_refresh_token", value=refresh_token)
        db.add(setting)
    db.commit()
    logger.info("Gmail refresh token saved successfully")
    return {"status": "success", "message": "Gmail authorized successfully. You can now send invite emails."}


@router.get("/gmail-auth-url")
def gmail_auth_url(request: Request, current_user: User = Depends(require_superadmin)):
    """Return the Google OAuth URL to authorize Gmail sending."""
    redirect_uri = os.getenv("GMAIL_REDIRECT_URI", str(request.base_url).rstrip("/") + "/api/auth/gmail/callback")
    from backend.services.oauth import build_state

    state = build_state("gmail", redirect_uri=redirect_uri)
    result = build_authorization_url(redirect_uri=redirect_uri, state=state)
    if result.get("error"):
        raise HTTPException(status_code=400, detail=result["error"])
    return {"authorization_url": result["url"]}


@router.get("/accounts-for-assignment")
def accounts_for_assignment(current_user: User = Depends(require_admin_or_superadmin), db: Session = Depends(get_db)):
    """List all accounts for the assignment multi-select dropdown."""
    accounts = db.query(Account).order_by(Account.name).all()
    return [{"id": a.id, "name": a.name} for a in accounts]


# ============================================================
# EMERGENCY: reset first superadmin password (CLI only)
# ============================================================
