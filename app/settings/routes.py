import os
import re
import secrets
import time

from flask import current_app, jsonify, render_template, request, session
from flask_login import current_user, login_required
from google import genai
from google.genai import types
import requests
from sqlalchemy.exc import SQLAlchemyError
from werkzeug.security import check_password_hash, generate_password_hash

from email_service import send_email_threaded

from . import settings_bp
from .crypto import decrypt_secret, encrypt_secret
from ..extensions import db
from ..models import SystemConfig, User

EMAIL_REGEX = re.compile(
    r"^[a-zA-Z0-9.!#$%&'*+/=?^_`{|}~-]+@"
    r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?"
    r"(?:\.[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?)*"
    r"\.[a-zA-Z]{2,}$"
)
OTP_TTL_SECONDS = 600


def _is_valid_email(email: str) -> bool:
    """Validate email format, length, and dot placement."""
    if not email or len(email) > 100:
        return False
    if ".." in email or email.startswith(".") or ".@" in email:
        return False
    return bool(EMAIL_REGEX.match(email))


def _clear_email_change_session():
    session.pop("pending_email", None)
    session.pop("email_change_otp", None)
    session.pop("email_change_expires", None)


def _mask_gemini_key(key: str) -> str:
    if not key:
        return ""
    return f"AIza••••{key[-4:]}" if len(key) > 4 else "AIza••••"


def _mask_cf_account(account_id: str) -> str:
    if not account_id:
        return ""
    if len(account_id) > 8:
        return f"{account_id[:4]}••••{account_id[-4:]}"
    return "••••"


def _get_role_attrs(role: str):
    prefix = "router" if role == "router" else "note"
    return {
        "provider": f"{prefix}_ai_provider",
        "gemini": f"{prefix}_gemini_key_encrypted",
        "cf_acct": f"{prefix}_cf_account_id_encrypted",
        "cf_tok": f"{prefix}_cf_api_token_encrypted",
    }


@settings_bp.route("/")
@login_required
def settings():
    """Render the user settings page."""
    note_provider = current_user.note_ai_provider or "gemini"
    note_gemini = decrypt_secret(current_user.note_gemini_key_encrypted) if current_user.note_gemini_key_encrypted else None
    note_cf_acct = decrypt_secret(current_user.note_cf_account_id_encrypted) if current_user.note_cf_account_id_encrypted else None
    note_cf_tok = decrypt_secret(current_user.note_cf_api_token_encrypted) if current_user.note_cf_api_token_encrypted else None
    note_configured = bool(note_cf_acct and note_cf_tok) if note_provider == "cloudflare" else bool(note_gemini)

    router_provider = current_user.router_ai_provider or "gemini"
    router_gemini = decrypt_secret(current_user.router_gemini_key_encrypted) if current_user.router_gemini_key_encrypted else None
    router_cf_acct = decrypt_secret(current_user.router_cf_account_id_encrypted) if current_user.router_cf_account_id_encrypted else None
    router_cf_tok = decrypt_secret(current_user.router_cf_api_token_encrypted) if current_user.router_cf_api_token_encrypted else None
    router_configured = bool(router_cf_acct and router_cf_tok) if router_provider == "cloudflare" else bool(router_gemini)

    config = SystemConfig.get_config()
    return render_template(
        "settings.html",
        user=current_user,
        note_provider=note_provider,
        note_configured=note_configured,
        note_has_gemini=bool(note_gemini),
        note_gemini_mask=_mask_gemini_key(note_gemini or ""),
        note_has_cf=bool(note_cf_acct and note_cf_tok),
        note_cf_account_mask=_mask_cf_account(note_cf_acct or ""),
        router_provider=router_provider,
        router_configured=router_configured,
        router_has_gemini=bool(router_gemini),
        router_gemini_mask=_mask_gemini_key(router_gemini or ""),
        router_has_cf=bool(router_cf_acct and router_cf_tok),
        router_cf_account_mask=_mask_cf_account(router_cf_acct or ""),
        auto_metadata_enabled=True if current_user.auto_metadata_enabled is None else current_user.auto_metadata_enabled,
        custom_ai_instructions=current_user.custom_ai_instructions or "",
        default_practice_count=current_user.default_practice_count or 10,
        is_admin=bool(current_user.is_admin),
        smtp_email=config.smtp_email or "",
        has_smtp_password=bool(config.smtp_app_password_encrypted),
        has_env_smtp=bool(os.getenv("EMAIL") and os.getenv("APP_PASSWORD")),
    )


@settings_bp.route("/update-username", methods=["POST"])
@login_required
def update_username():
    """Update the authenticated user's display username."""
    data = request.get_json(silent=True) or {}
    new_username = (data.get("username") or "").strip()
    if not new_username:
        return jsonify({"status": "error", "message": "Username cannot be empty."}), 400
    if len(new_username) > 250:
        return jsonify(
            {"status": "error", "message": "Username must be 250 characters or fewer."}
        ), 400

    existing = db.session.execute(
        db.select(User).where(User.name == new_username, User.id != current_user.id)
    ).scalar()
    if existing:
        return jsonify(
            {"status": "error", "message": "That username is already taken."}
        ), 400

    try:
        current_user.name = new_username
        db.session.commit()
        return jsonify(
            {
                "status": "success",
                "message": "Username updated.",
                "username": current_user.name,
            }
        )
    except SQLAlchemyError as e:
        db.session.rollback()
        current_app.logger.error("[settings.update_username] DB error: %s", e)
        return jsonify(
            {"status": "error", "message": "Could not update username."}
        ), 500


@settings_bp.route("/request-email-change", methods=["POST"])
@login_required
def request_email_change():
    """Validate a new email address and send a 6-digit verification OTP."""
    data = request.get_json(silent=True) or {}
    new_email = (data.get("email") or "").strip().lower()
    if not _is_valid_email(new_email):
        return jsonify(
            {"status": "error", "message": "Please enter a valid email address."}
        ), 400

    if new_email == (current_user.email or "").strip().lower():
        return jsonify(
            {"status": "error", "message": "New email must differ from your current email."}
        ), 400

    existing = db.session.execute(
        db.select(User).where(User.email == new_email, User.id != current_user.id)
    ).scalar()
    if existing:
        return jsonify(
            {"status": "error", "message": "That email address is already registered."}
        ), 400

    config = SystemConfig.get_config()
    if not (config.allow_separate_accounts and config.require_email_confirmation):
        try:
            current_user.email = new_email
            db.session.commit()
            _clear_email_change_session()
            return jsonify(
                {
                    "status": "success",
                    "requires_verification": False,
                    "email": current_user.email,
                    "message": "Email updated.",
                }
            )
        except SQLAlchemyError as e:
            db.session.rollback()
            current_app.logger.error("[settings.request_email_change] DB error: %s", e)
            return jsonify({"status": "error", "message": "Could not update email."}), 500

    otp = f"{secrets.randbelow(1000000):06d}"
    session["pending_email"] = new_email
    session["email_change_otp"] = otp
    session["email_change_expires"] = time.time() + OTP_TTL_SECONDS

    sent = send_email_threaded(
        new_email,
        "Verify your new NVLearn email",
        f"Your 6-digit verification code is: {otp}\n\nThis code expires in 10 minutes.",
    )
    if not sent:
        _clear_email_change_session()
        return jsonify(
            {"status": "error", "message": "Failed to send verification email."}
        ), 500

    return jsonify(
        {
            "status": "success",
            "requires_verification": True,
            "message": "Verification code sent to your new email.",
        }
    )


@settings_bp.route("/verify-email-change", methods=["POST"])
@login_required
def verify_email_change():
    """Verify the 6-digit OTP and commit the pending email change."""
    data = request.get_json(silent=True) or {}
    code = str(data.get("code") or "").strip()

    pending_email = session.get("pending_email")
    stored_otp = session.get("email_change_otp")
    expires_at = session.get("email_change_expires")

    if not pending_email or not stored_otp or not expires_at:
        return jsonify(
            {"status": "error", "message": "No pending email change found."}
        ), 400

    if time.time() > float(expires_at):
        _clear_email_change_session()
        return jsonify(
            {"status": "error", "message": "Verification code has expired. Please request a new one."}
        ), 400

    if not secrets.compare_digest(code, str(stored_otp)):
        return jsonify(
            {"status": "error", "message": "Invalid verification code."}
        ), 400

    existing = db.session.execute(
        db.select(User).where(User.email == pending_email, User.id != current_user.id)
    ).scalar()
    if existing:
        _clear_email_change_session()
        return jsonify(
            {"status": "error", "message": "That email address is already registered."}
        ), 400

    try:
        current_user.email = pending_email
        db.session.commit()
        _clear_email_change_session()
        return jsonify(
            {
                "status": "success",
                "message": "Email updated successfully.",
                "email": current_user.email,
            }
        )
    except SQLAlchemyError as e:
        db.session.rollback()
        current_app.logger.error("[settings.verify_email_change] DB error: %s", e)
        return jsonify(
            {"status": "error", "message": "Could not update email."}
        ), 500


@settings_bp.route("/cancel-email-change", methods=["POST"])
@login_required
def cancel_email_change():
    """Clear any pending email change state from the session."""
    _clear_email_change_session()
    return jsonify({"status": "success"})


@settings_bp.route("/change-password", methods=["POST"])
@login_required
def change_password():
    """Verify the current password and update to a new hashed password."""
    data = request.get_json(silent=True) or {}
    current_password = data.get("current_password") or ""
    new_password = data.get("new_password") or ""
    confirm_password = data.get("confirm_password") or ""

    if not current_password or not check_password_hash(current_user.password, current_password):
        return jsonify(
            {"status": "error", "message": "Current password is incorrect."}
        ), 400

    if len(new_password) < 6:
        return jsonify(
            {"status": "error", "message": "New password must be at least 6 characters long."}
        ), 400

    if new_password != confirm_password:
        return jsonify(
            {"status": "error", "message": "New passwords do not match."}
        ), 400

    if check_password_hash(current_user.password, new_password):
        return jsonify(
            {"status": "error", "message": "New password must differ from your current password."}
        ), 400

    try:
        current_user.password = generate_password_hash(
            new_password, method="pbkdf2:sha256", salt_length=16
        )
        db.session.commit()
        return jsonify(
            {"status": "success", "message": "Password updated successfully."}
        )
    except SQLAlchemyError as e:
        db.session.rollback()
        current_app.logger.error("[settings.change_password] DB error: %s", e)
        return jsonify(
            {"status": "error", "message": "Could not update password."}
        ), 500


@settings_bp.route("/save-ai-role", methods=["POST"])
@login_required
def save_ai_role():
    """Save the provider selection and encrypted credentials for an AI role ('note' or 'router')."""
    data = request.get_json(silent=True) or {}
    role = data.get("role")
    provider = data.get("provider")
    if role not in {"note", "router"}:
        return jsonify({"status": "error", "message": "Invalid AI role."}), 400
    if provider not in {"gemini", "cloudflare"}:
        return jsonify({"status": "error", "message": "Invalid AI provider."}), 400

    attrs = _get_role_attrs(role)
    role_label = "Intent Router" if role == "router" else "Note & Study Engine"
    mask = ""

    if provider == "gemini":
        api_key = (data.get("gemini_api_key") or "").strip()
        existing_enc = getattr(current_user, attrs["gemini"], None)
        if not api_key and not existing_enc:
            return jsonify(
                {"status": "error", "message": f"Please enter a Gemini API key for {role_label}."}
            ), 400
        if api_key:
            setattr(current_user, attrs["gemini"], encrypt_secret(api_key))
            mask = _mask_gemini_key(api_key)
        else:
            existing_plain = decrypt_secret(existing_enc) or ""
            mask = _mask_gemini_key(existing_plain)
    else:
        account_id = (data.get("cf_account_id") or "").strip()
        api_token = (data.get("cf_api_token") or "").strip()
        existing_acct = getattr(current_user, attrs["cf_acct"], None)
        existing_tok = getattr(current_user, attrs["cf_tok"], None)
        if not ((account_id and api_token) or (existing_acct and existing_tok)):
            return jsonify(
                {"status": "error", "message": f"Both Account ID and API Token are required for {role_label}."}
            ), 400
        if account_id:
            setattr(current_user, attrs["cf_acct"], encrypt_secret(account_id))
            mask = _mask_cf_account(account_id)
        else:
            mask = _mask_cf_account(decrypt_secret(existing_acct) or "")
        if api_token:
            setattr(current_user, attrs["cf_tok"], encrypt_secret(api_token))

    try:
        setattr(current_user, attrs["provider"], provider)
        db.session.commit()
        return jsonify(
            {
                "status": "success",
                "message": f"{role_label} settings saved.",
                "provider": provider,
                "configured": True,
                "mask": mask,
            }
        )
    except SQLAlchemyError as e:
        db.session.rollback()
        current_app.logger.error("[settings.save_ai_role] DB error: %s", e)
        return jsonify({"status": "error", "message": "Could not save AI settings."}), 500


@settings_bp.route("/test-ai-role", methods=["POST"])
@login_required
def test_ai_role():
    """Verify submitted or saved credentials for an AI role ('note' or 'router')."""
    data = request.get_json(silent=True) or {}
    role = data.get("role")
    provider = data.get("provider")
    if role not in {"note", "router"}:
        return jsonify({"status": "error", "message": "Invalid AI role."}), 400
    if provider not in {"gemini", "cloudflare"}:
        return jsonify({"status": "error", "message": "Invalid AI provider."}), 400

    attrs = _get_role_attrs(role)

    if provider == "gemini":
        api_key = (data.get("gemini_api_key") or "").strip()
        if not api_key:
            enc = getattr(current_user, attrs["gemini"], None)
            api_key = decrypt_secret(enc) or "" if enc else ""
        if not api_key:
            return jsonify(
                {"status": "error", "message": "Please enter or save a Gemini API key first."}
            ), 400
        try:
            test_client = genai.Client(api_key=api_key)
            test_client.models.generate_content(
                model="gemini-3.5-flash-lite",
                contents="Reply with OK",
                config=types.GenerateContentConfig(max_output_tokens=5),
            )
            return jsonify({"status": "success", "message": "Gemini key verified successfully."})
        except Exception as e:
            current_app.logger.warning("[settings.test_ai_role] Gemini failed: %s", e)
            return jsonify(
                {"status": "error", "message": f"Gemini verification failed: {str(e)}"}
            ), 400

    account_id = (data.get("cf_account_id") or "").strip()
    api_token = (data.get("cf_api_token") or "").strip()
    if not account_id:
        enc_acct = getattr(current_user, attrs["cf_acct"], None)
        account_id = decrypt_secret(enc_acct) or "" if enc_acct else ""
    if not api_token:
        enc_tok = getattr(current_user, attrs["cf_tok"], None)
        api_token = decrypt_secret(enc_tok) or "" if enc_tok else ""

    if not account_id or not api_token:
        return jsonify(
            {"status": "error", "message": "Please enter or save both Account ID and API Token first."}
        ), 400

    url = f"https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/run/@cf/zai-org/glm-4.7-flash"
    try:
        res = requests.post(
            url,
            headers={
                "Authorization": f"Bearer {api_token}",
                "Content-Type": "application/json",
            },
            json={
                "messages": [{"role": "user", "content": "Reply with OK"}],
                "max_tokens": 5,
            },
            timeout=20,
        )
        if res.status_code != 200:
            return jsonify(
                {
                    "status": "error",
                    "message": f"Cloudflare verification failed (HTTP {res.status_code}).",
                }
            ), 400
        return jsonify(
            {"status": "success", "message": "Cloudflare Workers AI verified successfully."}
        )
    except Exception as e:
        current_app.logger.warning("[settings.test_ai_role] Cloudflare failed: %s", e)
        return jsonify(
            {"status": "error", "message": f"Cloudflare verification failed: {str(e)}"}
        ), 400


@settings_bp.route("/remove-ai-role", methods=["POST"])
@login_required
def remove_ai_role():
    """Clear all saved API credentials for an AI role ('note' or 'router')."""
    data = request.get_json(silent=True) or {}
    role = data.get("role")
    if role not in {"note", "router"}:
        return jsonify({"status": "error", "message": "Invalid AI role."}), 400

    attrs = _get_role_attrs(role)
    role_label = "Intent Router" if role == "router" else "Note & Study Engine"
    try:
        setattr(current_user, attrs["gemini"], None)
        setattr(current_user, attrs["cf_acct"], None)
        setattr(current_user, attrs["cf_tok"], None)
        db.session.commit()
        return jsonify(
            {"status": "success", "message": f"{role_label} credentials removed."}
        )
    except SQLAlchemyError as e:
        db.session.rollback()
        current_app.logger.error("[settings.remove_ai_role] DB error: %s", e)
        return jsonify({"status": "error", "message": "Could not remove AI credentials."}), 500


@settings_bp.route("/save-ai-preferences", methods=["POST"])
@login_required
def save_ai_preferences():
    """Save auto-metadata toggle, custom study instructions, and practice count."""
    data = request.get_json(silent=True) or {}
    auto_metadata = data.get("auto_metadata_enabled")
    custom_instructions = (data.get("custom_ai_instructions") or "").strip()[:500]
    practice_count = data.get("default_practice_count")

    try:
        practice_count_int = int(practice_count)
    except (TypeError, ValueError):
        return jsonify({"status": "error", "message": "Invalid practice count."}), 400

    if practice_count_int not in {5, 10, 15}:
        return jsonify(
            {"status": "error", "message": "Default practice count must be 5, 10, or 15."}
        ), 400

    try:
        current_user.auto_metadata_enabled = bool(auto_metadata)
        current_user.custom_ai_instructions = custom_instructions or None
        current_user.default_practice_count = practice_count_int
        db.session.commit()
        return jsonify(
            {"status": "success", "message": "AI preferences saved."}
        )
    except SQLAlchemyError as e:
        db.session.rollback()
        current_app.logger.error("[settings.save_ai_preferences] DB error: %s", e)
        return jsonify({"status": "error", "message": "Could not save AI preferences."}), 500


@settings_bp.route("/update-instance-auth", methods=["POST"])
@login_required
def update_instance_auth():
    """Update system-wide account mode and SMTP configuration (admin only)."""
    if not current_user.is_admin:
        return jsonify({"status": "error", "message": "Admin privileges required."}), 403

    data = request.get_json(silent=True) or {}
    allow_separate = bool(data.get("allow_separate_accounts"))
    require_email = bool(data.get("require_email_confirmation", True))
    smtp_email = (data.get("smtp_email") or "").strip()
    smtp_app_password = (data.get("smtp_app_password") or "").strip()
    admin_email = (data.get("admin_email") or "").strip().lower()
    admin_password = data.get("admin_password") or ""
    confirm_admin_password = data.get("confirm_admin_password") or ""

    config = SystemConfig.get_config()
    was_single_user = not config.allow_separate_accounts

    if was_single_user and allow_separate:
        effective_admin_email = admin_email or (current_user.email or "").strip().lower()
        if effective_admin_email == "local@nvlearn.local" or not _is_valid_email(effective_admin_email):
            return jsonify(
                {
                    "status": "error",
                    "message": "Please enter a valid login email address for your admin account.",
                }
            ), 400
        if effective_admin_email != (current_user.email or "").strip().lower():
            existing = db.session.execute(
                db.select(User).where(
                    User.email == effective_admin_email, User.id != current_user.id
                )
            ).scalar()
            if existing:
                return jsonify(
                    {"status": "error", "message": "That email address is already registered."}
                ), 400
            current_user.email = effective_admin_email

        if len(admin_password) < 6:
            return jsonify(
                {
                    "status": "error",
                    "message": "Please set an admin password (at least 6 characters) before enabling separate accounts.",
                }
            ), 400
        if admin_password != confirm_admin_password:
            return jsonify(
                {"status": "error", "message": "Admin passwords do not match."}
            ), 400
        current_user.password = generate_password_hash(
            admin_password, method="pbkdf2:sha256", salt_length=16
        )

    if allow_separate and require_email:
        has_env_smtp = bool(os.getenv("EMAIL") and os.getenv("APP_PASSWORD"))
        effective_email = smtp_email or config.smtp_email or ""
        has_password = bool(smtp_app_password or config.smtp_app_password_encrypted)
        if not (effective_email and has_password) and not has_env_smtp:
            return jsonify(
                {
                    "status": "error",
                    "message": "Gmail address and App Password are required when email confirmation is enabled.",
                }
            ), 400
        if smtp_email:
            config.smtp_email = smtp_email
        if smtp_app_password:
            config.smtp_app_password_encrypted = encrypt_secret(smtp_app_password)

    try:
        config.allow_separate_accounts = allow_separate
        config.require_email_confirmation = require_email if allow_separate else False
        db.session.commit()
        return jsonify(
            {
                "status": "success",
                "message": "Instance authentication settings saved.",
                "allow_separate_accounts": config.allow_separate_accounts,
                "require_email_confirmation": config.require_email_confirmation,
            }
        )
    except SQLAlchemyError as e:
        db.session.rollback()
        current_app.logger.error("[settings.update_instance_auth] DB error: %s", e)
        return jsonify(
            {"status": "error", "message": "Could not save instance settings."}
        ), 500
