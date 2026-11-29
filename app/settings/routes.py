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


@settings_bp.route("/")
@login_required
def settings():
    """Render the user settings page."""
    gemini_key = decrypt_secret(current_user.gemini_api_key_encrypted) if current_user.gemini_api_key_encrypted else None
    cf_account_id = decrypt_secret(current_user.cf_account_id_encrypted) if current_user.cf_account_id_encrypted else None
    cf_api_token = decrypt_secret(current_user.cf_api_token_encrypted) if current_user.cf_api_token_encrypted else None

    config = SystemConfig.get_config()
    return render_template(
        "settings.html",
        user=current_user,
        has_gemini_key=bool(gemini_key),
        gemini_key_mask=_mask_gemini_key(gemini_key or ""),
        has_cf_credentials=bool(cf_account_id and cf_api_token),
        cf_account_mask=_mask_cf_account(cf_account_id or ""),
        ai_provider_order=current_user.ai_provider_order or "gemini_first",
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


@settings_bp.route("/save-gemini-key", methods=["POST"])
@login_required
def save_gemini_key():
    """Encrypt and save the user's personal Gemini API key."""
    data = request.get_json(silent=True) or {}
    api_key = (data.get("api_key") or "").strip()
    if not api_key:
        return jsonify({"status": "error", "message": "API key cannot be empty."}), 400
    try:
        current_user.gemini_api_key_encrypted = encrypt_secret(api_key)
        db.session.commit()
        return jsonify(
            {
                "status": "success",
                "message": "Gemini API key saved.",
                "mask": _mask_gemini_key(api_key),
            }
        )
    except SQLAlchemyError as e:
        db.session.rollback()
        current_app.logger.error("[settings.save_gemini_key] DB error: %s", e)
        return jsonify({"status": "error", "message": "Could not save Gemini API key."}), 500


@settings_bp.route("/remove-gemini-key", methods=["POST"])
@login_required
def remove_gemini_key():
    """Remove the user's personal Gemini API key."""
    try:
        current_user.gemini_api_key_encrypted = None
        db.session.commit()
        return jsonify(
            {"status": "success", "message": "Personal Gemini API key removed."}
        )
    except SQLAlchemyError as e:
        db.session.rollback()
        current_app.logger.error("[settings.remove_gemini_key] DB error: %s", e)
        return jsonify({"status": "error", "message": "Could not remove Gemini API key."}), 500


@settings_bp.route("/test-gemini-key", methods=["POST"])
@login_required
def test_gemini_key():
    """Verify a provided or saved Gemini API key with a minimal request."""
    data = request.get_json(silent=True) or {}
    api_key = (data.get("api_key") or "").strip()
    if not api_key and current_user.gemini_api_key_encrypted:
        api_key = decrypt_secret(current_user.gemini_api_key_encrypted) or ""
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
        current_app.logger.warning("[settings.test_gemini_key] Verification failed: %s", e)
        return jsonify(
            {"status": "error", "message": f"Gemini verification failed: {str(e)}"}
        ), 400


@settings_bp.route("/save-cloudflare-key", methods=["POST"])
@login_required
def save_cloudflare_key():
    """Encrypt and save the user's Cloudflare Workers AI credentials."""
    data = request.get_json(silent=True) or {}
    account_id = (data.get("account_id") or "").strip()
    api_token = (data.get("api_token") or "").strip()
    if not account_id or not api_token:
        return jsonify(
            {"status": "error", "message": "Both Account ID and API Token are required."}
        ), 400
    try:
        current_user.cf_account_id_encrypted = encrypt_secret(account_id)
        current_user.cf_api_token_encrypted = encrypt_secret(api_token)
        db.session.commit()
        return jsonify(
            {
                "status": "success",
                "message": "Cloudflare credentials saved.",
                "mask": _mask_cf_account(account_id),
            }
        )
    except SQLAlchemyError as e:
        db.session.rollback()
        current_app.logger.error("[settings.save_cloudflare_key] DB error: %s", e)
        return jsonify({"status": "error", "message": "Could not save Cloudflare credentials."}), 500


@settings_bp.route("/remove-cloudflare-key", methods=["POST"])
@login_required
def remove_cloudflare_key():
    """Remove the user's Cloudflare Workers AI credentials."""
    try:
        current_user.cf_account_id_encrypted = None
        current_user.cf_api_token_encrypted = None
        db.session.commit()
        return jsonify(
            {"status": "success", "message": "Cloudflare credentials removed."}
        )
    except SQLAlchemyError as e:
        db.session.rollback()
        current_app.logger.error("[settings.remove_cloudflare_key] DB error: %s", e)
        return jsonify({"status": "error", "message": "Could not remove Cloudflare credentials."}), 500


@settings_bp.route("/test-cloudflare-key", methods=["POST"])
@login_required
def test_cloudflare_key():
    """Verify provided or saved Cloudflare Workers AI credentials with a minimal request."""
    data = request.get_json(silent=True) or {}
    account_id = (data.get("account_id") or "").strip()
    api_token = (data.get("api_token") or "").strip()
    if not account_id and current_user.cf_account_id_encrypted:
        account_id = decrypt_secret(current_user.cf_account_id_encrypted) or ""
    if not api_token and current_user.cf_api_token_encrypted:
        api_token = decrypt_secret(current_user.cf_api_token_encrypted) or ""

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
        current_app.logger.warning("[settings.test_cloudflare_key] Verification failed: %s", e)
        return jsonify(
            {"status": "error", "message": f"Cloudflare verification failed: {str(e)}"}
        ), 400


@settings_bp.route("/save-ai-preferences", methods=["POST"])
@login_required
def save_ai_preferences():
    """Save AI routing order, auto-metadata toggle, custom instructions, and practice count."""
    data = request.get_json(silent=True) or {}
    provider_order = data.get("ai_provider_order")
    auto_metadata = data.get("auto_metadata_enabled")
    custom_instructions = (data.get("custom_ai_instructions") or "").strip()[:500]
    practice_count = data.get("default_practice_count")

    if provider_order not in {"gemini_first", "cloudflare_first", "gemini_only"}:
        return jsonify({"status": "error", "message": "Invalid AI provider order."}), 400

    try:
        practice_count_int = int(practice_count)
    except (TypeError, ValueError):
        return jsonify({"status": "error", "message": "Invalid practice count."}), 400

    if practice_count_int not in {5, 10, 15}:
        return jsonify(
            {"status": "error", "message": "Default practice count must be 5, 10, or 15."}
        ), 400

    try:
        current_user.ai_provider_order = provider_order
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
