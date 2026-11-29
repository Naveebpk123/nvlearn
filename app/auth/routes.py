from datetime import datetime, timezone
import os
import re
import secrets

from flask import (
    current_app, flash, redirect, render_template, request,
    session, url_for, jsonify,
)
from flask_login import current_user, login_required, login_user, logout_user
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from werkzeug.security import check_password_hash, generate_password_hash

from . import bp
from ..config import Config
from ..extensions import db
from ..models import SystemConfig, User
from ..services.auth_service import _clear_pending_auth, _verification_is_valid
from ..settings.crypto import encrypt_secret
from email_service import send_email_threaded, test_smtp_connection
from forms import LoginForm, RegisterForm, VerificationForm
from utils import create_code

SETUP_EMAIL_REGEX = re.compile(
    r"^[a-zA-Z0-9.!#$%&'*+/=?^_`{|}~-]+@"
    r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?"
    r"(?:\.[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?)*"
    r"\.[a-zA-Z]{2,}$"
)


@bp.route("/setup", methods=["GET", "POST"])
def setup():
    """First-run setup screen for choosing single-user local mode or multi-user mode."""
    config = SystemConfig.get_config()
    user_count = db.session.scalar(db.select(db.func.count(User.id))) or 0

    if user_count > 0 or config.setup_completed:
        if not config.allow_separate_accounts:
            return redirect(url_for("main.home"))
        return redirect(url_for("auth.login"))

    has_env_smtp = bool(os.getenv("EMAIL") and os.getenv("APP_PASSWORD"))

    if request.method == "POST":
        allow_separate = request.form.get("allow_separate_accounts") == "on"

        if not allow_separate:
            local_name = (request.form.get("local_username") or "").strip() or "Student"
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
                db.session.add(local_user)
                db.session.commit()
                login_user(local_user, remember=True)
                flash(f"Welcome to NVLearn, {local_user.name}!", "success")
                return redirect(url_for("main.home"))
            except SQLAlchemyError as e:
                db.session.rollback()
                current_app.logger.error("[setup] DB error in local mode setup: %s", e)
                flash("Could not complete setup. Please try again.", "error")
                return render_template("setup.html", has_env_smtp=has_env_smtp)

        # Multi-user mode
        require_email_confirmation = request.form.get("require_email_confirmation") == "on"
        smtp_email = (request.form.get("smtp_email") or "").strip()
        smtp_app_password = (request.form.get("smtp_app_password") or "").strip()
        username = (request.form.get("username") or "").strip()
        email = (request.form.get("email") or "").strip().lower()
        password = request.form.get("password") or ""
        confirm_password = request.form.get("confirm_password") or ""

        form_state = {
            "allow_separate": True,
            "require_email_confirmation": require_email_confirmation,
            "smtp_email": smtp_email,
            "username": username,
            "email": email,
        }

        if not username or len(username) > 250:
            flash("Admin username is required (max 250 characters).", "error")
            return render_template("setup.html", has_env_smtp=has_env_smtp, **form_state)

        if not email or len(email) > 100 or ".." in email or not SETUP_EMAIL_REGEX.match(email):
            flash("Please enter a valid admin email address.", "error")
            return render_template("setup.html", has_env_smtp=has_env_smtp, **form_state)

        if len(password) < 6:
            flash("Password must be at least 6 characters long.", "error")
            return render_template("setup.html", has_env_smtp=has_env_smtp, **form_state)

        if password != confirm_password:
            flash("Passwords do not match.", "error")
            return render_template("setup.html", has_env_smtp=has_env_smtp, **form_state)

        if require_email_confirmation:
            if (not smtp_email or not smtp_app_password) and not has_env_smtp:
                flash("Gmail address and App Password are required when email confirmation is enabled.", "error")
                return render_template("setup.html", has_env_smtp=has_env_smtp, **form_state)
            if smtp_email and smtp_app_password:
                config.smtp_email = smtp_email
                config.smtp_app_password_encrypted = encrypt_secret(smtp_app_password)

        try:
            config.allow_separate_accounts = True
            config.require_email_confirmation = require_email_confirmation
            config.setup_completed = True

            admin_user = User(
                name=username[:250],
                email=email[:100],
                password=generate_password_hash(
                    password, method="pbkdf2:sha256", salt_length=16
                ),
                is_admin=True,
            )
            db.session.add(admin_user)
            db.session.commit()
            login_user(admin_user, remember=True)
            flash(f"Setup complete! Welcome, {admin_user.name}.", "success")
            return redirect(url_for("main.home"))
        except SQLAlchemyError as e:
            db.session.rollback()
            current_app.logger.error("[setup] DB error in multi-user setup: %s", e)
            flash("Could not complete setup. Please try again.", "error")
            return render_template("setup.html", has_env_smtp=has_env_smtp, **form_state)

    return render_template("setup.html", has_env_smtp=has_env_smtp)


@bp.route("/setup/test-smtp", methods=["POST"])
def test_smtp():
    """Verify Gmail SMTP credentials during first-run setup or admin settings."""
    config = SystemConfig.get_config()
    if config.setup_completed and not (current_user.is_authenticated and current_user.is_admin):
        return jsonify({"status": "error", "message": "Unauthorized."}), 403

    data = request.get_json(silent=True) or {}
    smtp_email = (data.get("smtp_email") or "").strip()
    app_password = (data.get("smtp_app_password") or "").strip()

    if not smtp_email:
        smtp_email = config.smtp_email or os.getenv("EMAIL") or ""
    if not app_password and config.smtp_app_password_encrypted:
        from ..settings.crypto import decrypt_secret
        app_password = decrypt_secret(config.smtp_app_password_encrypted) or ""
    if not app_password:
        app_password = os.getenv("APP_PASSWORD") or ""

    ok, msg = test_smtp_connection(smtp_email, app_password)
    if ok:
        return jsonify({"status": "success", "message": msg})
    return jsonify({"status": "error", "message": msg}), 400


@bp.route("/register", methods=["GET", "POST"])
def register():
    """Registration: supports optional email 2FA code or direct account creation."""
    config = SystemConfig.get_config()
    if not config.allow_separate_accounts:
        return redirect(url_for("main.home"))

    if session.get("pending_register"):
        form = VerificationForm()
        if form.validate_on_submit():
            is_valid, message = _verification_is_valid(form.code.data.strip())
            if not is_valid:
                flash(message, "error")
                return render_template(
                    "register.html",
                    form=form,
                    show_code=True,
                    verification_email=session.get("pending_auth_email"),
                )
            pending_register = session.get("pending_register")
            try:
                user = User(
                    email=pending_register["email"],
                    name=pending_register["name"],
                    password=pending_register["password"],
                )
                db.session.add(user)
                db.session.commit()
                login_user(user, remember=True)
                _clear_pending_auth()
                flash(f"Created new account for {user.name}", "success")
                return redirect(url_for("notes.notes"))
            except IntegrityError as e:
                db.session.rollback()
                _clear_pending_auth()
                current_app.logger.warning(
                    "[register] Duplicate email on verification commit: %s", e
                )
                flash("That email address is already registered.", "error")
            except SQLAlchemyError as e:
                db.session.rollback()
                current_app.logger.error("[register] DB error creating user: %s", e)
                flash("An unexpected error occurred. Please try again.", "error")
        return render_template(
            "register.html",
            form=form,
            show_code=True,
            verification_email=session.get("pending_auth_email"),
        )

    form = RegisterForm()
    if form.validate_on_submit():
        try:
            _clear_pending_auth()
            existing_user = db.session.execute(
                db.select(User).where(User.email == form.email.data)
            ).scalar()
            if existing_user:
                flash("That email address is already registered.", "error")
                return render_template("register.html", form=form, show_code=False)

            hashed_password = generate_password_hash(
                form.password.data, method="pbkdf2:sha256", salt_length=16
            )

            if not config.require_email_confirmation:
                user = User(
                    email=form.email.data,
                    name=form.name.data,
                    password=hashed_password,
                )
                db.session.add(user)
                db.session.commit()
                login_user(user, remember=True)
                flash(f"Created new account for {user.name}", "success")
                return redirect(url_for("main.home"))

            verification_code = create_code()
            session["pending_register"] = {
                "name": form.name.data,
                "email": form.email.data,
                "password": hashed_password,
            }
            session["pending_auth_code"] = verification_code
            session["pending_auth_expires_at"] = (
                datetime.now(timezone.utc).timestamp() + Config.VERIFICATION_TTL_SECONDS
            )
            session["pending_auth_email"] = form.email.data
            if not send_email_threaded(
                form.email.data,
                "Verify your NVLearn account",
                f"Your 6-digit verification code is: {verification_code}\n\nThis code expires in 10 minutes.",
            ):
                raise RuntimeError("Failed to send verification email.")

            flash(f"Type the 6 digit code sent to {form.email.data}.", "success")
            return render_template(
                "register.html",
                form=VerificationForm(),
                show_code=True,
                verification_email=form.email.data,
            )
        except IntegrityError as e:
            db.session.rollback()
            current_app.logger.warning("[register] Duplicate email: %s", e)
            flash("That email address is already registered.", "error")
        except SQLAlchemyError as e:
            db.session.rollback()
            current_app.logger.error("[register] DB error: %s", e)
            flash("An unexpected error occurred. Please try again.", "error")
        except Exception as e:
            db.session.rollback()
            current_app.logger.exception("[register] Unexpected error: %s", e)
            flash("Failed to send email. Try to register again.", "error")
    return render_template("register.html", form=form)


@bp.route("/login", methods=["GET", "POST"])
def login():
    """Login: supports optional email 2FA code or direct credential sign-in."""
    config = SystemConfig.get_config()
    if not config.allow_separate_accounts:
        return redirect(url_for("main.home"))

    if session.get("pending_login"):
        form = VerificationForm()
        if form.validate_on_submit():
            is_valid, message = _verification_is_valid(form.code.data.strip())
            if not is_valid:
                flash(message, "error")
                return render_template(
                    "login.html",
                    form=form,
                    show_code=True,
                    verification_email=session.get("pending_auth_email"),
                )
            pending_login = session.get("pending_login")
            try:
                user = db.session.get(User, pending_login["user_id"])
                if not user:
                    _clear_pending_auth()
                    flash(
                        "Your account could not be found. Please login again.", "error"
                    )
                    return redirect(url_for("auth.login"))
                login_user(user)
                _clear_pending_auth()
                flash(f"Welcome back {user.name}", "success")
                return redirect(url_for("notes.notes"))
            except SQLAlchemyError as e:
                current_app.logger.error(
                    "[login] DB error during verification: %s", e
                )
                flash("Internal database communication mismatch.", "error")
        return render_template(
            "login.html",
            form=form,
            show_code=True,
            verification_email=session.get("pending_auth_email"),
        )

    form = LoginForm()
    if form.validate_on_submit():
        try:
            _clear_pending_auth()
            user = db.session.execute(
                db.select(User).where(User.email == form.email.data)
            ).scalar()
            if user and check_password_hash(user.password, form.password.data):
                if not config.require_email_confirmation:
                    login_user(user, remember=True)
                    flash(f"Welcome back {user.name}", "success")
                    next_url = request.args.get("next")
                    return redirect(next_url or url_for("main.home"))

                verification_code = create_code()
                session["pending_login"] = {"user_id": user.id}
                session["pending_auth_code"] = verification_code
                session["pending_auth_expires_at"] = (
                    datetime.now(timezone.utc).timestamp()
                    + Config.VERIFICATION_TTL_SECONDS
                )
                session["pending_auth_email"] = user.email
                send_email_threaded(
                    user.email,
                    "Verify your NVLearn login",
                    f"Your 6-digit verification code is: {verification_code}\n\nThis code expires in 10 minutes.",
                )
                flash(f"Type the 6 digit code sent to {user.email}.", "success")
                return render_template(
                    "login.html",
                    form=VerificationForm(),
                    show_code=True,
                    verification_email=user.email,
                )
            else:
                flash("Incorrect login credentials.", "error")
        except SQLAlchemyError as e:
            current_app.logger.error(
                "[login] DB error during login for email=%s: %s",
                form.email.data, e,
            )
            flash("Internal database communication mismatch.", "error")
    return render_template("login.html", form=form, show_code=False)


@bp.route("/logout", methods=["GET", "POST"])
@login_required
def logout():
    config = SystemConfig.get_config()
    if not config.allow_separate_accounts:
        return redirect(url_for("main.home"))

    try:
        logout_user()
        current_app.logger.info("[logout] User logged out successfully.")
        return jsonify(["Logged out successfully", "success"])
    except Exception as e:
        current_app.logger.error("[logout] Logout failed: %s", e)
        return jsonify(["Logout failed", "error"])
