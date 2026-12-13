"""Jinja2Templates configuration with Flask-compatible url_for, flashes, and context injection."""

from pathlib import Path
from typing import Any
from urllib.parse import urlencode

from fastapi import Request
from fastapi.templating import Jinja2Templates
from jinja2 import pass_context

from ..config import Config
from ..models import SystemConfig
from .auth import AnonymousUser
from .context import app_config_var
from .csrf import csrf_token
from .flash import get_flashed_messages

BASE_DIR = Path(__file__).resolve().parent.parent.parent
TEMPLATES_DIR = BASE_DIR / "templates"
STATIC_DIR = BASE_DIR / "static"

ENDPOINT_MAP: dict[str, str] = {
    "main.home": "home",
    "main.about": "about",
    "auth.setup": "setup",
    "auth.test_smtp": "test_smtp",
    "auth.register": "register",
    "auth.login": "login",
    "auth.logout": "logout",
    "notes.notes": "notes",
    "notes.add_note": "add_note",
    "notes.edit_note": "edit_note",
    "notes.move_to_bin": "move_to_bin",
    "notes.note_bin": "note_bin",
    "notes.delete": "delete",
    "notes.restore": "restore",
    "notes.search": "search",
    "notes.search_results": "search_results",
    "notes.save_mermaid_notes": "save_mermaid_notes",
    "notes.mark_mermaid_pending": "mark_mermaid_pending",
    "notes.pending_mermaid_notes": "pending_mermaid_notes",
    "uploads.upload_note_file": "upload_note_file",
    "diagrams.save_diagram": "save_diagram",
    "diagrams.restore_diagrams": "restore_diagrams",
    "diagrams.get_diagram_image": "get_diagram_image",
    "diagrams.get_diagram_data": "get_diagram_data",
    "diagrams.cleanup_draft_diagrams": "cleanup_draft_diagrams",
    "ai.ai_chat": "ai_chat",
    "ai.ai_response": "ai_response",
    "chat.list_sessions": "list_sessions",
    "chat.get_session": "get_session",
    "chat.delete_session": "delete_session",
    "chat.rename_session": "rename_session",
    "practice.view_flashcards": "view_flashcards",
    "practice.save_flashcard": "save_flashcard",
    "practice.delete_flashcard": "delete_flashcard",
    "practice.take_quiz": "take_quiz",
    "practice.get_quiz_data": "get_quiz_data",
    "practice.save_quiz": "save_quiz",
    "practice.rename_quiz": "rename_quiz",
    "practice.delete_quiz": "delete_quiz",
    "practice.quiz_attempts": "quiz_attempts",
    "practice.practice_hub": "practice_hub",
    "settings.settings": "settings_index",
    "settings.index": "settings_index",
    "settings.update_username": "update_username",
    "settings.request_email_change": "request_email_change",
    "settings.verify_email_change": "verify_email_change",
    "settings.cancel_email_change": "cancel_email_change",
    "settings.change_password": "change_password",
    "settings.fetch_role_models": "fetch_role_models",
    "settings.save_ai_role": "save_ai_role",
    "settings.test_ai_role": "test_ai_role",
    "settings.remove_ai_role": "remove_ai_role",
    "settings.save_ai_preferences": "save_ai_preferences",
    "settings.save_break_preferences": "save_break_preferences",
    "settings.update_instance_auth": "update_instance_auth",
}

ROUTE_TO_FLASK_ENDPOINT: dict[str, str] = {}
for _flask_ep, _route_name in ENDPOINT_MAP.items():
    if _flask_ep != "settings.index":
        ROUTE_TO_FLASK_ENDPOINT.setdefault(_route_name, _flask_ep)


def _iter_routes(routes):
    """Yield leaf Starlette/FastAPI routes recursively across included APIRouters."""
    for route in routes:
        if hasattr(route, "param_convertors"):
            yield route
        nested = getattr(route, "routes", None) or getattr(
            getattr(route, "original_router", None), "routes", None
        )
        if nested:
            yield from _iter_routes(nested)


def resolve_flask_url(request: Request, endpoint: str, **params: Any) -> str:
    """Resolve Flask-style endpoints and static filename params using Starlette routing."""
    if endpoint == "static":
        path = params.pop("filename", None) or params.pop("path", "")
        base = str(request.app.url_path_for("static", path=path))
        if params:
            return f"{base}?{urlencode(params)}"
        return base

    target_name = ENDPOINT_MAP.get(
        endpoint, endpoint.split(".", 1)[1] if "." in endpoint else endpoint
    )

    path_param_names: set[str] = set()
    for route in _iter_routes(request.app.routes):
        if getattr(route, "name", None) == target_name:
            path_param_names = set(getattr(route, "param_convertors", {}).keys())
            break

    path_params = {k: params[k] for k in list(params) if k in path_param_names}
    query_params = {k: params[k] for k in list(params) if k not in path_param_names}
    base = str(request.app.url_path_for(target_name, **path_params))
    if query_params:
        return f"{base}?{urlencode(query_params)}"
    return base


@pass_context
def _jinja_url_for(context: dict, endpoint: str, **params: Any) -> str:
    return resolve_flask_url(context["request"], endpoint, **params)


@pass_context
def _jinja_get_flashed_messages(context: dict, with_categories: bool = False):
    return get_flashed_messages(context["request"], with_categories=with_categories)


@pass_context
def _jinja_csrf_token(context: dict) -> str:
    return csrf_token(context["request"])


templates = Jinja2Templates(directory=str(TEMPLATES_DIR))
templates.env.globals["url_for"] = _jinja_url_for
templates.env.globals["get_flashed_messages"] = _jinja_get_flashed_messages
templates.env.globals["csrf_token"] = _jinja_csrf_token


def get_current_endpoint(request: Request) -> str:
    """Return a Flask-style dotted endpoint string for the matched FastAPI route."""
    route = request.scope.get("route")
    route_name = getattr(route, "name", None) if route is not None else None
    if route_name:
        return ROUTE_TO_FLASK_ENDPOINT.get(route_name, route_name)
    return getattr(request.state, "endpoint", "") or ""


def build_template_context(request: Request, **extra: Any) -> dict[str, Any]:
    """Assemble shared Jinja context (current_user, system_config, Draw.io flags, timeouts)."""
    current_user = getattr(request.state, "user", None) or AnonymousUser()
    db = getattr(request.state, "db", None)

    drawio_index = STATIC_DIR / "vendor" / "drawio" / "index.html"
    drawio_is_local = drawio_index.is_file()
    drawio_base_url = (
        resolve_flask_url(request, "static", filename="vendor/drawio/index.html")
        if drawio_is_local
        else "https://embed.diagrams.net/"
    )

    sys_cfg = None
    if db is not None:
        try:
            sys_cfg = SystemConfig.get_config(db)
        except Exception:
            sys_cfg = None

    cfg = getattr(request.app.state, "config", None) or app_config_var.get() or Config
    default_timeout = getattr(cfg, "AI_REQUEST_TIMEOUT", 180)
    raw_timeout = (
        getattr(current_user, "ai_request_timeout", None)
        if getattr(current_user, "is_authenticated", False)
        else None
    )
    try:
        ai_request_timeout = max(
            15, min(600, int(raw_timeout if raw_timeout is not None else default_timeout))
        )
    except (TypeError, ValueError):
        ai_request_timeout = 180

    ctx: dict[str, Any] = {
        "request": request,
        "current_user": current_user,
        "system_config": sys_cfg,
        "drawio_base_url": drawio_base_url,
        "drawio_is_local": drawio_is_local,
        "ai_request_timeout": ai_request_timeout,
        "current_endpoint": get_current_endpoint(request),
    }
    ctx.update(extra)
    return ctx


def render_template(
    request: Request,
    template_name: str,
    status_code: int = 200,
    **context: Any,
):
    """Render a Jinja2 template with NVLearn's global template context."""
    ctx = build_template_context(request, **context)
    return templates.TemplateResponse(
        request=request,
        name=template_name,
        context=ctx,
        status_code=status_code,
    )
