import re
import secrets
import time

from flask import current_app, jsonify, render_template, request, session
from flask_login import current_user, login_required
from sqlalchemy.exc import SQLAlchemyError
from werkzeug.security import check_password_hash, generate_password_hash

from email_service import send_email_threaded

from . import settings_bp
from ..extensions import db
from ..models import User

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


@settings_bp.route("/")
@login_required
def settings():
    """Render the user settings page."""
    return render_template("settings.html", user=current_user)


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
