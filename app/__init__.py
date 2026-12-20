"""FastAPI application factory, middleware, error handlers, and APScheduler lifespan."""

from contextlib import asynccontextmanager
import json
import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, select
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.sessions import SessionMiddleware

from .config import Config
from .core.auth import (
    LoginRedirectRequired,
    is_api_request,
    load_request_user,
)
from .core.context import app_config_var, current_db_var, current_user_var
from .core.database import Base, SessionLocal, create_engine_and_session
from .core.flash import is_fetch_or_json_request
from .core.rate_limit import RateLimitExceeded
from .core.templates import STATIC_DIR, render_template
from .jobs import start_scheduler, stop_scheduler
from .models import SystemConfig, User

logger = logging.getLogger(__name__)


def create_app(config_class=Config) -> FastAPI:
    """Application factory: configure FastAPI, SessionMiddleware, routers, DB, and scheduler."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    cfg_instance = config_class() if isinstance(config_class, type) else config_class
    app_config_var.set(cfg_instance)

    db_url = getattr(cfg_instance, "SQLALCHEMY_DATABASE_URI", Config.SQLALCHEMY_DATABASE_URI)
    is_testing = bool(getattr(cfg_instance, "TESTING", False))
    engine, session_factory = create_engine_and_session(db_url, testing=is_testing)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if not is_testing:
            start_scheduler(app)
        try:
            yield
        finally:
            stop_scheduler()

    app = FastAPI(title="NVLearn", lifespan=lifespan)
    app.state.config = cfg_instance
    app.state.engine = engine
    app.state.session_factory = session_factory

    if STATIC_DIR.is_dir():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    # Innermost HTTP middleware: serialize session flashes onto JSON/fetch responses
    @app.middleware("http")
    async def flash_header_middleware(request: Request, call_next):
        response = await call_next(request)
        if (
            "session" in request.scope
            and request.session.get("_flashes")
            and is_fetch_or_json_request(request, response)
        ):
            flashes = request.session.pop("_flashes", [])
            if flashes:
                response.headers["X-Flash-Messages"] = json.dumps(flashes)
        return response

    # Request DB + first-run /setup guard + Single-User Local auto-login middleware
    @app.middleware("http")
    async def request_context_and_auth_middleware(request: Request, call_next):
        cfg_token = app_config_var.set(app.state.config)
        path = request.url.path or "/"
        if path.startswith("/static/"):
            try:
                return await call_next(request)
            finally:
                app_config_var.reset(cfg_token)

        db = app.state.session_factory()
        db_token = current_db_var.set(db)
        user_token = current_user_var.set(None)
        request.state.db = db
        try:
            sys_cfg = SystemConfig.get_config(db)
            user_count = db.scalar(select(func.count(User.id))) or 0

            # Case A: First-run setup required
            if user_count == 0 and not sys_cfg.setup_completed:
                if path not in {"/setup", "/setup/test-smtp"}:
                    return RedirectResponse(url="/setup", status_code=302)

            user = load_request_user(request, db)
            request.state.user = user
            if getattr(user, "is_authenticated", False):
                current_user_var.set(user)

            # Case B: Single-User Local Mode redirects /login and /register home
            if not sys_cfg.allow_separate_accounts and path in {"/login", "/register"}:
                return RedirectResponse(url="/", status_code=302)

            return await call_next(request)
        finally:
            current_user_var.reset(user_token)
            current_db_var.reset(db_token)
            app_config_var.reset(cfg_token)
            db.close()

    # Outermost middleware: Starlette cookie-backed SessionMiddleware
    secret_key = str(getattr(cfg_instance, "SECRET_KEY", None) or Config.SECRET_KEY)
    app.add_middleware(
        SessionMiddleware,
        secret_key=secret_key,
        session_cookie="nvlearn_session",
        same_site="lax",
    )

    from . import models  # noqa: F401
    from .ai import router as ai_router
    from .auth import router as auth_router
    from .chat import router as chat_router
    from .diagrams import router as diagrams_router
    from .main import router as main_router
    from .notes import router as notes_router
    from .practice import router as practice_router
    from .settings import router as settings_router
    from .uploads import router as uploads_router

    app.include_router(main_router)
    app.include_router(auth_router)
    app.include_router(notes_router)
    app.include_router(uploads_router)
    app.include_router(diagrams_router)
    app.include_router(ai_router)
    app.include_router(chat_router)
    app.include_router(practice_router)
    app.include_router(settings_router)

    @app.exception_handler(RateLimitExceeded)
    async def handle_rate_limit_exceeded(request: Request, exc: RateLimitExceeded):
        return JSONResponse(
            {
                "error": exc.message,
                "message": exc.message,
                "retry_after": exc.retry_after,
            },
            status_code=429,
            headers={"Retry-After": str(exc.retry_after)},
        )

    @app.exception_handler(LoginRedirectRequired)
    async def handle_login_redirect(request: Request, exc: LoginRedirectRequired):
        target = f"/login?next={exc.next_url}" if exc.next_url else "/login"
        return RedirectResponse(url=target, status_code=302)

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(request: Request, exc: StarletteHTTPException):
        code = exc.status_code
        if code == 400:
            logger.warning("[http 400] %s %s", request.method, request.url.path)
            msg = "Bad request. Please check your input and try again."
            title = "Bad Request"
        elif code == 401:
            msg = "Authentication required. Please log in to continue."
            title = "Authentication Required"
        elif code == 403:
            logger.warning("[http 403] %s %s", request.method, request.url.path)
            msg = "You do not have permission to access this resource."
            title = "Access Denied"
        elif code == 404:
            msg = "The requested resource was not found."
            title = "Not Found"
        else:
            msg = "An unexpected server error occurred. Please try again."
            title = "Server Error"

        if is_api_request(request):
            return JSONResponse({"error": True, "msg": msg, "message": msg}, status_code=code)

        if code == 401:
            return RedirectResponse(url="/login", status_code=302)

        if code == 404:
            try:
                return render_template(request, "404.html", status_code=404)
            except Exception:
                return JSONResponse({"error": True, "msg": msg, "message": msg}, status_code=404)

        try:
            return render_template(
                request,
                "error.html",
                status_code=code,
                error_title=title,
                error_message=msg,
            )
        except Exception:
            return JSONResponse({"error": True, "msg": msg, "message": msg}, status_code=code)

    @app.exception_handler(Exception)
    async def handle_internal_error(request: Request, exc: Exception):
        logger.exception(
            "[http 500] Unhandled error on %s %s", request.method, request.url.path
        )
        msg = "An unexpected server error occurred. Please try again."
        if is_api_request(request):
            return JSONResponse({"error": True, "msg": msg, "message": msg}, status_code=500)
        try:
            return render_template(
                request,
                "error.html",
                status_code=500,
                error_title="Server Error",
                error_message=msg,
            )
        except Exception:
            return JSONResponse({"error": True, "msg": msg, "message": msg}, status_code=500)

    logger.info("FastAPI application initialized.")
    return app


__all__ = ["Base", "SessionLocal", "create_app"]
