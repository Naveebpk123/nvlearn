"""Session-backed verification helpers for multi-user registration and login."""

from datetime import datetime, timezone
from typing import MutableMapping


MAX_OTP_ATTEMPTS = 5


def _clear_pending_auth(session: MutableMapping) -> None:
    """Remove all pending 2FA registration/login keys from the session."""
    session.pop("pending_register", None)
    session.pop("pending_login", None)
    session.pop("pending_auth_code", None)
    session.pop("pending_auth_expires_at", None)
    session.pop("pending_auth_email", None)
    session.pop("pending_auth_attempts", None)


def _verification_is_valid(session: MutableMapping, submitted_code: str):
    """Validate the submitted 6-digit 2FA code against session state and TTL; return (ok, error_msg)."""
    expected_code = session.get("pending_auth_code")
    expires_at = session.get("pending_auth_expires_at")
    if not expected_code or not expires_at:
        return False, "Your verification session expired. Please start again."
    if datetime.now(timezone.utc).timestamp() > float(expires_at):
        _clear_pending_auth(session)
        return False, "Your verification code expired. Please start again."
    if submitted_code != expected_code:
        attempts = int(session.get("pending_auth_attempts") or 0) + 1
        session["pending_auth_attempts"] = attempts
        if attempts >= MAX_OTP_ATTEMPTS:
            _clear_pending_auth(session)
            return False, "Too many incorrect verification attempts. Please start again."
        return False, "That verification code is incorrect."
    return True, ""
