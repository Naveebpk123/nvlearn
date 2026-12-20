"""First-run setup, registration, login, 6-digit OTP verification, and logout routes."""

import asyncio
from datetime import datetime, timezone
import logging
import os
import re
import secrets
from typing import Optional

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from email_service import send_email_threaded, test_smtp_connection
from utils import create_code

from ..config import Config
from ..core.auth import get_current_user, login_user, logout_user, require_user
from ..core.csrf import require_csrf
from ..core.database import get_db
from ..core.flash import flash
from ..core.rate_limit import (
    RateLimitExceeded,
    enforce_limit,
    get_client_ip,
    limit_by_ip,
    normalize_email_key,
)
from ..core.security import check_password_hash, generate_password_hash
from ..core.templates import render_template
from ..models import SystemConfig, User
from ..services.auth_service import _clear_pending_auth, _verification_is_valid
from ..settings.crypto import decrypt_secret, encrypt_secret

logger = logging.getLogger(__name__)
router = APIRouter()

SETUP_EMAIL_REGEX = re.compile(
    r"^[a-zA-Z0-9.!#$%&'*+/=?^_`{|}~-]+@"
    r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?"
    r"(?:\.[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?)*"
    r"\.[a-zA-Z]{2,}$"
)


def _is_valid_email(email: str) -> bool:
    return bool(
        email and len(email) <= 100 and ".." not in email and SETUP_EMAIL_REGEX.match(email)
    )


def _safe_next_url(next_url: Optional[str]) -> Optional[str]:
    if not next_url:
        return None
    if next_url.startswith("/") and not next_url.startswith("//"):
        return next_url
    return None


@router.get("/setup", response_class=HTMLResponse, name="setup")
def setup_page(request: Request, db: Session = Depends(get_db)):
    """Render first-run setup screen when no users exist."""
    config = SystemConfig.get_config(db)
    user_count = db.scalar(select(func.count(User.id))) or 0
    if user_count > 0 or config.setup_completed:
        target = "/" if not config.allow_separate_accounts else "/login"
        return RedirectResponse(url=target, status_code=303)

    has_env_smtp = bool(os.getenv("EMAIL") and os.getenv("APP_PASSWORD"))
    return render_template(request, "setup.html", has_env_smtp=has_env_smtp)


@router.post("/setup", response_class=HTMLResponse, name="setup")
def setup_submit(
    request: Request,
    db: Session = Depends(get_db),
    csrf_token: Optional[str] = Form(default=None),
    allow_separate_accounts: Optional[str] = Form(default=None),
    local_username: str = Form(default=""),
    require_email_confirmation: Optional[str] = Form(default=None),
    smtp_email: str = Form(default=""),
    smtp_app_password: str = Form(default=""),
    username: str = Form(default=""),
    email: str = Form(default=""),
    password: str = Form(default=""),
    confirm_password: str = Form(default=""),
):
    """Handle first-run setup submission for single-user local or multi-user mode."""
    require_csrf(request, csrf_token)
    config = SystemConfig.get_config(db)
    user_count = db.scalar(select(func.count(User.id))) or 0
    if user_count > 0 or config.setup_completed:
        target = "/" if not config.allow_separate_accounts else "/login"
        return RedirectResponse(url=target, status_code=303)

    has_env_smtp = bool(os.getenv("EMAIL") and os.getenv("APP_PASSWORD"))
    allow_separate = allow_separate_accounts == "on"

    if not allow_separate:
        local_name = local_username.strip() or "Student"
        try:
            config.allow_separate_accounts = False
            config.require_email_confirmation = False
            config.setup_completed = True

            local_user = User(
                name=local_name[:250],
                email="local@nvlearn.local",
                password=generate_password_hash(
                    secrets.token_urlsafe(32),
                    method="pbkdf2:sha256",
                    salt_length=16,
                ),
                is_admin=True,
            )
            db.add(local_user)
            db.commit()
            login_user(request, local_user)
            flash(request, f"Welcome to NVLearn, {local_user.name}!", "success")
            return RedirectResponse(url="/", status_code=303)
        except SQLAlchemyError as e:
            db.rollback()
            logger.error("[setup] DB error in local mode setup: %s", e)
            flash(request, "Could not complete setup. Please try again.", "error")
            return render_template(request, "setup.html", has_env_smtp=has_env_smtp)

    require_email = require_email_confirmation == "on"
    clean_smtp_email = smtp_email.strip()
    clean_smtp_pw = smtp_app_password.strip()
    clean_username = username.strip()
    clean_email = email.strip().lower()

    form_state = {
        "allow_separate": True,
        "require_email_confirmation": require_email,
        "smtp_email": clean_smtp_email,
        "username": clean_username,
        "email": clean_email,
    }

    if not clean_username or len(clean_username) > 250:
        flash(request, "Admin username is required (max 250 characters).", "error")
        return render_template(request, "setup.html", has_env_smtp=has_env_smtp, **form_state)

    if not _is_valid_email(clean_email):
        flash(request, "Please enter a valid admin email address.", "error")
        return render_template(request, "setup.html", has_env_smtp=has_env_smtp, **form_state)

    if len(password) < 6:
        flash(request, "Password must be at least 6 characters long.", "error")
        return render_template(request, "setup.html", has_env_smtp=has_env_smtp, **form_state)

    if password != confirm_password:
        flash(request, "Passwords do not match.", "error")
        return render_template(request, "setup.html", has_env_smtp=has_env_smtp, **form_state)

    if require_email:
        if (not clean_smtp_email or not clean_smtp_pw) and not has_env_smtp:
            flash(
                request,
                "Gmail address and App Password are required when email confirmation is enabled.",
                "error",
            )
            return render_template(request, "setup.html", has_env_smtp=has_env_smtp, **form_state)
        if clean_smtp_email and clean_smtp_pw:
            config.smtp_email = clean_smtp_email
            config.smtp_app_password_encrypted = encrypt_secret(clean_smtp_pw)

    try:
        config.allow_separate_accounts = True
        config.require_email_confirmation = require_email
        config.setup_completed = True

        admin_user = User(
            name=clean_username[:250],
            email=clean_email[:100],
            password=generate_password_hash(
                password, method="pbkdf2:sha256", salt_length=16
            ),
            is_admin=True,
        )
        db.add(admin_user)
        db.commit()
        login_user(request, admin_user)
        flash(request, f"Setup complete! Welcome, {admin_user.name}.", "success")
        return RedirectResponse(url="/", status_code=303)
    except SQLAlchemyError as e:
        db.rollback()
        logger.error("[setup] DB error in multi-user setup: %s", e)
        flash(request, "Could not complete setup. Please try again.", "error")
        return render_template(request, "setup.html", has_env_smtp=has_env_smtp, **form_state)


@router.post(
    "/setup/test-smtp",
    name="test_smtp",
    dependencies=[
        Depends(
            limit_by_ip(
                "test_smtp",
                5,
                300,
                "Too many attempts. Please wait {retry_after} seconds and try again.",
            )
        )
    ],
)
async def test_smtp(
    request: Request,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user),
):
    """Verify Gmail SMTP credentials during first-run setup or admin settings."""
    config = SystemConfig.get_config(db)
    if config.setup_completed and not (current_user is not None and current_user.is_admin):
        return JSONResponse({"status": "error", "message": "Unauthorized."}, status_code=403)

    try:
        data = await request.json()
        if not isinstance(data, dict):
            data = {}
    except Exception:
        data = {}

    smtp_email = (data.get("smtp_email") or "").strip()
    app_password = (data.get("smtp_app_password") or "").strip()

    if not smtp_email:
        smtp_email = config.smtp_email or os.getenv("EMAIL") or ""
    if not app_password and config.smtp_app_password_encrypted:
        app_password = decrypt_secret(config.smtp_app_password_encrypted) or ""
    if not app_password:
        app_password = os.getenv("APP_PASSWORD") or ""

    ok, msg = await asyncio.to_thread(test_smtp_connection, smtp_email, app_password)
    if ok:
        return JSONResponse({"status": "success", "message": msg})
    return JSONResponse({"status": "error", "message": msg}, status_code=400)


@router.get("/register", response_class=HTMLResponse, name="register")
def register_page(request: Request, db: Session = Depends(get_db)):
    """Render registration or pending email verification form."""
    config = SystemConfig.get_config(db)
    if not config.allow_separate_accounts:
        return RedirectResponse(url="/", status_code=303)

    if request.session.get("pending_register"):
        return render_template(
            request,
            "register.html",
            show_code=True,
            verification_email=request.session.get("pending_auth_email"),
            errors={},
            form_data={},
        )

    return render_template(
        request, "register.html", show_code=False, errors={}, form_data={}
    )


@router.post("/register", response_class=HTMLResponse, name="register")
def register_submit(
    request: Request,
    db: Session = Depends(get_db),
    csrf_token: Optional[str] = Form(default=None),
    code: str = Form(default=""),
    name: str = Form(default=""),
    email: str = Form(default=""),
    password: str = Form(default=""),
):
    """Handle account registration and optional 6-digit email OTP verification."""
    require_csrf(request, csrf_token)
    config = SystemConfig.get_config(db)
    if not config.allow_separate_accounts:
        return RedirectResponse(url="/", status_code=303)

    if request.session.get("pending_register"):
        ip = get_client_ip(request)
        pending_email = normalize_email_key(request.session.get("pending_auth_email") or "")
        try:
            enforce_limit(
                f"otp:ip_email:{ip}:{pending_email}",
                5,
                600,
                "Too many attempts. Please wait {retry_after} seconds and try again.",
            )
        except RateLimitExceeded as exc:
            flash(request, exc.message, "error")
            resp = render_template(
                request,
                "register.html",
                status_code=429,
                show_code=True,
                verification_email=request.session.get("pending_auth_email"),
                errors={},
                form_data={"code": code.strip()},
            )
            resp.headers["Retry-After"] = str(exc.retry_after)
            return resp

        submitted_code = code.strip()
        errors: dict[str, str] = {}
        if not submitted_code:
            errors["code"] = "Verification code is required."
        elif not re.fullmatch(r"\d{6}", submitted_code):
            errors["code"] = "The code must be 6 digits."

        if errors:
            return render_template(
                request,
                "register.html",
                show_code=True,
                verification_email=request.session.get("pending_auth_email"),
                errors=errors,
                form_data={"code": submitted_code},
            )

        is_valid, message = _verification_is_valid(request.session, submitted_code)
        if not is_valid:
            flash(request, message, "error")
            return render_template(
                request,
                "register.html",
                show_code=True,
                verification_email=request.session.get("pending_auth_email"),
                errors={},
                form_data={"code": submitted_code},
            )

        pending_register = request.session.get("pending_register")
        try:
            user = User(
                email=pending_register["email"],
                name=pending_register["name"],
                password=pending_register["password"],
            )
            db.add(user)
            db.commit()
            login_user(request, user)
            _clear_pending_auth(request.session)
            flash(request, f"Created new account for {user.name}", "success")
            return RedirectResponse(url="/notes", status_code=303)
        except IntegrityError as e:
            db.rollback()
            _clear_pending_auth(request.session)
            logger.warning("[register] Duplicate email on verification commit: %s", e)
            flash(request, "That email address is already registered.", "error")
        except SQLAlchemyError as e:
            db.rollback()
            logger.error("[register] DB error creating user: %s", e)
            flash(request, "An unexpected error occurred. Please try again.", "error")

        return render_template(
            request,
            "register.html",
            show_code=False,
            errors={},
            form_data={},
        )

    clean_name = name.strip()
    clean_email = email.strip()
    form_data = {"name": clean_name, "email": clean_email}

    ip = get_client_ip(request)
    try:
        enforce_limit(
            f"register:ip:{ip}",
            5,
            3600,
            "Too many attempts. Please wait {retry_after} seconds and try again.",
        )
    except RateLimitExceeded as exc:
        flash(request, exc.message, "error")
        resp = render_template(
            request,
            "register.html",
            status_code=429,
            show_code=False,
            errors={},
            form_data=form_data,
        )
        resp.headers["Retry-After"] = str(exc.retry_after)
        return resp

    errors = {}
    if not clean_name:
        errors["name"] = "This field is required."
    elif len(clean_name) > 250:
        errors["name"] = "Field cannot be longer than 250 characters."
    if not clean_email:
        errors["email"] = "This field is required."
    elif not _is_valid_email(clean_email):
        errors["email"] = "Invalid email address."
    if not password:
        errors["password"] = "This field is required."
    elif len(password) < 6:
        errors["password"] = "Field must be at least 6 characters long."

    if errors:
        return render_template(
            request, "register.html", show_code=False, errors=errors, form_data=form_data
        )

    try:
        _clear_pending_auth(request.session)
        existing_user = db.scalars(
            select(User).where(User.email == clean_email)
        ).first()
        if existing_user:
            flash(request, "That email address is already registered.", "error")
            return render_template(
                request, "register.html", show_code=False, errors={}, form_data=form_data
            )

        hashed_password = generate_password_hash(
            password, method="pbkdf2:sha256", salt_length=16
        )

        if not config.require_email_confirmation:
            user = User(
                email=clean_email,
                name=clean_name,
                password=hashed_password,
            )
            db.add(user)
            db.commit()
            login_user(request, user)
            flash(request, f"Created new account for {user.name}", "success")
            return RedirectResponse(url="/", status_code=303)

        verification_code = create_code()
        request.session["pending_register"] = {
            "name": clean_name,
            "email": clean_email,
            "password": hashed_password,
        }
        request.session["pending_auth_code"] = verification_code
        request.session["pending_auth_expires_at"] = (
            datetime.now(timezone.utc).timestamp() + Config.VERIFICATION_TTL_SECONDS
        )
        request.session["pending_auth_email"] = clean_email
        if not send_email_threaded(
            clean_email,
            "Verify your NVLearn account",
            f"Your 6-digit verification code is: {verification_code}\n\nThis code expires in 10 minutes.",
        ):
            raise RuntimeError("Failed to send verification email.")

        flash(request, f"Type the 6 digit code sent to {clean_email}.", "success")
        return render_template(
            request,
            "register.html",
            show_code=True,
            verification_email=clean_email,
            errors={},
            form_data={},
        )
    except IntegrityError as e:
        db.rollback()
        logger.warning("[register] Duplicate email: %s", e)
        flash(request, "That email address is already registered.", "error")
    except SQLAlchemyError as e:
        db.rollback()
        logger.error("[register] DB error: %s", e)
        flash(request, "An unexpected error occurred. Please try again.", "error")
    except Exception as e:
        db.rollback()
        logger.exception("[register] Unexpected error: %s", e)
        flash(request, "Failed to send email. Try to register again.", "error")

    return render_template(
        request, "register.html", show_code=False, errors={}, form_data=form_data
    )


@router.get("/login", response_class=HTMLResponse, name="login")
def login_page(request: Request, db: Session = Depends(get_db)):
    """Render login or pending email verification form."""
    config = SystemConfig.get_config(db)
    if not config.allow_separate_accounts:
        return RedirectResponse(url="/", status_code=303)

    if request.session.get("pending_login"):
        return render_template(
            request,
            "login.html",
            show_code=True,
            verification_email=request.session.get("pending_auth_email"),
            errors={},
            form_data={},
        )

    return render_template(
        request, "login.html", show_code=False, errors={}, form_data={}
    )


@router.post("/login", response_class=HTMLResponse, name="login")
def login_submit(
    request: Request,
    db: Session = Depends(get_db),
    csrf_token: Optional[str] = Form(default=None),
    code: str = Form(default=""),
    email: str = Form(default=""),
    password: str = Form(default=""),
):
    """Handle login credentials and optional 6-digit email OTP verification."""
    require_csrf(request, csrf_token)
    config = SystemConfig.get_config(db)
    if not config.allow_separate_accounts:
        return RedirectResponse(url="/", status_code=303)

    if request.session.get("pending_login"):
        ip = get_client_ip(request)
        pending_email = normalize_email_key(request.session.get("pending_auth_email") or "")
        try:
            enforce_limit(
                f"otp:ip_email:{ip}:{pending_email}",
                5,
                600,
                "Too many attempts. Please wait {retry_after} seconds and try again.",
            )
        except RateLimitExceeded as exc:
            flash(request, exc.message, "error")
            resp = render_template(
                request,
                "login.html",
                status_code=429,
                show_code=True,
                verification_email=request.session.get("pending_auth_email"),
                errors={},
                form_data={"code": code.strip()},
            )
            resp.headers["Retry-After"] = str(exc.retry_after)
            return resp

        submitted_code = code.strip()
        errors: dict[str, str] = {}
        if not submitted_code:
            errors["code"] = "Verification code is required."
        elif not re.fullmatch(r"\d{6}", submitted_code):
            errors["code"] = "The code must be 6 digits."

        if errors:
            return render_template(
                request,
                "login.html",
                show_code=True,
                verification_email=request.session.get("pending_auth_email"),
                errors=errors,
                form_data={"code": submitted_code},
            )

        is_valid, message = _verification_is_valid(request.session, submitted_code)
        if not is_valid:
            flash(request, message, "error")
            return render_template(
                request,
                "login.html",
                show_code=True,
                verification_email=request.session.get("pending_auth_email"),
                errors={},
                form_data={"code": submitted_code},
            )

        pending_login = request.session.get("pending_login")
        try:
            user = db.get(User, pending_login["user_id"])
            if not user:
                _clear_pending_auth(request.session)
                flash(
                    request,
                    "Your account could not be found. Please login again.",
                    "error",
                )
                return RedirectResponse(url="/login", status_code=303)
            login_user(request, user)
            _clear_pending_auth(request.session)
            flash(request, f"Welcome back {user.name}", "success")
            return RedirectResponse(url="/notes", status_code=303)
        except SQLAlchemyError as e:
            logger.error("[login] DB error during verification: %s", e)
            flash(request, "Internal database communication mismatch.", "error")

        return render_template(
            request,
            "login.html",
            show_code=True,
            verification_email=request.session.get("pending_auth_email"),
            errors={},
            form_data={},
        )

    clean_email = email.strip()
    form_data = {"email": clean_email}

    ip = get_client_ip(request)
    try:
        if clean_email:
            enforce_limit(
                f"login:ip_email:{ip}:{normalize_email_key(clean_email)}",
                5,
                300,
                "Too many attempts. Please wait {retry_after} seconds and try again.",
            )
        enforce_limit(
            f"login:ip:{ip}",
            20,
            300,
            "Too many attempts. Please wait {retry_after} seconds and try again.",
        )
    except RateLimitExceeded as exc:
        flash(request, exc.message, "error")
        resp = render_template(
            request,
            "login.html",
            status_code=429,
            show_code=False,
            errors={},
            form_data=form_data,
        )
        resp.headers["Retry-After"] = str(exc.retry_after)
        return resp

    errors = {}
    if not clean_email:
        errors["email"] = "This field is required."
    elif not _is_valid_email(clean_email):
        errors["email"] = "Invalid email address."
    if not password:
        errors["password"] = "This field is required."

    if errors:
        return render_template(
            request, "login.html", show_code=False, errors=errors, form_data=form_data
        )

    try:
        _clear_pending_auth(request.session)
        user = db.scalars(select(User).where(User.email == clean_email)).first()
        if user and check_password_hash(user.password, password):
            if not config.require_email_confirmation:
                login_user(request, user)
                flash(request, f"Welcome back {user.name}", "success")
                next_url = _safe_next_url(request.query_params.get("next"))
                return RedirectResponse(url=next_url or "/", status_code=303)

            verification_code = create_code()
            request.session["pending_login"] = {"user_id": user.id}
            request.session["pending_auth_code"] = verification_code
            request.session["pending_auth_expires_at"] = (
                datetime.now(timezone.utc).timestamp() + Config.VERIFICATION_TTL_SECONDS
            )
            request.session["pending_auth_email"] = user.email
            send_email_threaded(
                user.email,
                "Verify your NVLearn login",
                f"Your 6-digit verification code is: {verification_code}\n\nThis code expires in 10 minutes.",
            )
            flash(request, f"Type the 6 digit code sent to {user.email}.", "success")
            return render_template(
                request,
                "login.html",
                show_code=True,
                verification_email=user.email,
                errors={},
                form_data={},
            )
        else:
            flash(request, "Incorrect login credentials.", "error")
    except SQLAlchemyError as e:
        logger.error("[login] DB error during login for email=%s: %s", clean_email, e)
        flash(request, "Internal database communication mismatch.", "error")

    return render_template(
        request, "login.html", show_code=False, errors={}, form_data=form_data
    )


@router.api_route("/logout", methods=["GET", "POST"], name="logout")
def logout(
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_user),
):
    """Log out the current user when running in multi-user mode."""
    config = SystemConfig.get_config(db)
    if not config.allow_separate_accounts:
        return RedirectResponse(url="/", status_code=303)

    try:
        logout_user(request)
        logger.info("[logout] User logged out successfully.")
        return JSONResponse(["Logged out successfully", "success"])
    except Exception as e:
        logger.error("[logout] Logout failed: %s", e)
        return JSONResponse(["Logout failed", "error"])
