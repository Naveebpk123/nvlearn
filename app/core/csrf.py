"""Session-backed CSRF token generation and validation."""

import secrets

from fastapi import HTTPException, Request

from .context import app_config_var


def csrf_enabled() -> bool:
    """Return whether CSRF enforcement is enabled for the active configuration."""
    cfg = app_config_var.get()
    return bool(getattr(cfg, "CSRF_ENABLED", True))


def csrf_token(request: Request) -> str:
    """Return (and lazily create) the session's CSRF token."""
    if "session" not in request.scope:
        return ""
    token = request.session.get("_csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        request.session["_csrf_token"] = token
    return token


def validate_csrf(request: Request, submitted_token: str | None) -> bool:
    """Return True if CSRF validation passes (or is disabled in test configuration)."""
    if not csrf_enabled():
        return True
    if "session" not in request.scope:
        return False
    expected = request.session.get("_csrf_token")
    if not expected or not submitted_token:
        return False
    return secrets.compare_digest(str(submitted_token), str(expected))


def require_csrf(request: Request, submitted_token: str | None) -> None:
    """Raise HTTP 400 if CSRF validation fails."""
    if not validate_csrf(request, submitted_token):
        raise HTTPException(
            status_code=400,
            detail="Invalid or missing CSRF token. Please refresh the page and try again.",
        )
