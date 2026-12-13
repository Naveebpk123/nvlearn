"""Authentication, user loading, session login/logout, and authorization dependencies."""

from typing import Optional
from urllib.parse import quote

from fastapi import Depends, HTTPException, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session, object_session

from ..models import SystemConfig, User
from .context import current_user_var
from .database import get_db
from .flash import flash


class AnonymousUser:
    """Flask-Login-compatible anonymous user sentinel for templates and helpers."""

    is_authenticated: bool = False
    is_admin: bool = False
    id: Optional[int] = None
    name: str = ""
    email: str = ""


class LoginRedirectRequired(Exception):
    """Raised on HTML routes when authentication is required and the client should be redirected."""

    def __init__(self, next_url: str = ""):
        self.next_url = next_url
        super().__init__("Authentication required")


def is_api_request(request: Request) -> bool:
    """Return True when the incoming request expects a JSON/API error rather than an HTML redirect."""
    path = request.url.path or ""
    if path.startswith("/api/"):
        return True
    x_requested = (request.headers.get("x-requested-with") or "").lower()
    if x_requested in {"fetch", "xmlhttprequest"}:
        return True
    content_type = (request.headers.get("content-type") or "").lower()
    if "application/json" in content_type:
        return True
    accept = (request.headers.get("accept") or "").lower()
    if "application/json" in accept and "text/html" not in accept:
        return True
    return False


def login_user(request: Request, user: User) -> None:
    """Persist user ID in Starlette session and populate request/context state."""
    if "session" in request.scope:
        request.session["user_id"] = user.id
    request.state.user = user
    current_user_var.set(user)


def logout_user(request: Request) -> None:
    """Clear authenticated user from session and request/context state."""
    if "session" in request.scope:
        request.session.pop("user_id", None)
    anon = AnonymousUser()
    request.state.user = anon
    current_user_var.set(None)


def load_request_user(request: Request, db: Session) -> User | AnonymousUser:
    """Resolve current user for the request (handling Single-User Local Mode auto-login)."""
    config = SystemConfig.get_config(db)

    if not config.allow_separate_accounts:
        user_count = db.scalar(select(func.count(User.id))) or 0
        if user_count > 0:
            local_user = (
                db.scalars(select(User).where(User.email == "local@nvlearn.local")).first()
                or db.scalars(select(User).order_by(User.id.asc())).first()
            )
            if local_user is not None:
                if "session" in request.scope and request.session.get("user_id") != local_user.id:
                    request.session["user_id"] = local_user.id
                return local_user

    if "session" in request.scope:
        raw_id = request.session.get("user_id")
        if raw_id is not None:
            try:
                user = db.get(User, int(raw_id))
                if user is not None:
                    return user
            except (TypeError, ValueError):
                pass
            request.session.pop("user_id", None)

    return AnonymousUser()


def get_current_user(
    request: Request, db: Session = Depends(get_db)
) -> Optional[User]:
    """FastAPI dependency returning the authenticated User, or None if anonymous."""
    state_user = getattr(request.state, "user", None)
    if state_user is None:
        state_user = load_request_user(request, db)
        request.state.user = state_user
    if getattr(state_user, "is_authenticated", False):
        if (
            object_session(state_user) is not db
            and getattr(state_user, "id", None) is not None
        ):
            reloaded = db.get(User, state_user.id)
            if reloaded is not None:
                state_user = reloaded
                request.state.user = state_user
        current_user_var.set(state_user)
        return state_user
    return None


def require_user(
    request: Request,
    user: Optional[User] = Depends(get_current_user),
) -> User:
    """FastAPI dependency enforcing authentication via 401 JSON or 302 login redirect."""
    if user is not None:
        return user

    if is_api_request(request):
        raise HTTPException(status_code=401, detail="Authentication required.")

    flash(request, "Please log in to access this page.", "error")
    next_path = request.url.path or "/"
    if request.url.query:
        next_path = f"{next_path}?{request.url.query}"
    raise LoginRedirectRequired(next_url=quote(next_path, safe="/?=&"))


def require_admin(
    user: User = Depends(require_user),
) -> User:
    """FastAPI dependency enforcing admin privileges."""
    if not getattr(user, "is_admin", False):
        raise HTTPException(status_code=403, detail="Admin privileges required.")
    return user
