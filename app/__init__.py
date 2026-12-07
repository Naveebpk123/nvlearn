import logging
import os

from flask import Flask, jsonify, redirect, render_template, request, url_for
from flask_login import current_user, login_user

from .config import Config
from .extensions import db, login_manager, migrate


import sqlite3
from sqlalchemy import event
from sqlalchemy.engine import Engine

@event.listens_for(Engine, "connect")
def _set_sqlite_pragma(dbapi_connection, connection_record):
    """Enable WAL mode and a 30s busy timeout on SQLite connections to reduce lock errors."""
    print(f"[sqlite] connect fired for {type(dbapi_connection).__module__}.{type(dbapi_connection).__name__}")
    if not isinstance(dbapi_connection, sqlite3.Connection):
        print(f"[sqlite] NOT a sqlite3.Connection — skipping")
        return

    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("PRAGMA journal_mode=WAL;")
        journal = cursor.execute("PRAGMA journal_mode;").fetchone()
        print(f"[sqlite] journal_mode after set: {journal}")

        cursor.execute("PRAGMA busy_timeout=30000;")
        timeout = cursor.execute("PRAGMA busy_timeout;").fetchone()
        print(f"[sqlite] busy_timeout after set: {timeout}")
    except Exception as e:
        print(f"[sqlite] PRAGMA failed: {type(e).__name__}: {e}")
    finally:
        cursor.close()

def create_app(config_class=Config):
    """Application factory: configure Flask, register blueprints, initialize DB, and start scheduler."""
    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

    app = Flask(
        __name__,
        template_folder=os.path.join(base_dir, "templates"),
        static_folder=os.path.join(base_dir, "static"),
    )
    app.config.from_object(config_class)

    logging.basicConfig(
        level=logging.DEBUG,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    app.logger.setLevel(logging.DEBUG)
    app.logger.info("Flask application initialized — logging is active.")

    db.init_app(app)
    migrate.init_app(app, db)
    login_manager.init_app(app)

    from . import models  # noqa: F401

    from .main import bp as main_bp
    from .auth import bp as auth_bp
    from .notes import bp as notes_bp
    from .uploads import bp as uploads_bp
    from .diagrams import bp as diagrams_bp
    from .ai import bp as ai_bp
    from .practice import bp as practice_bp
    from .chat import bp as chat_bp
    from .settings import settings_bp

    app.register_blueprint(main_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(notes_bp)
    app.register_blueprint(uploads_bp)
    app.register_blueprint(diagrams_bp)
    app.register_blueprint(ai_bp)
    app.register_blueprint(practice_bp)
    app.register_blueprint(chat_bp)
    app.register_blueprint(settings_bp)

    @app.context_processor
    def inject_system_config():
        from .models import SystemConfig

        drawio_index = os.path.join(
            app.static_folder or "", "vendor", "drawio", "index.html"
        )
        drawio_is_local = os.path.isfile(drawio_index)
        drawio_base_url = (
            url_for("static", filename="vendor/drawio/index.html")
            if drawio_is_local
            else "https://embed.diagrams.net/"
        )

        try:
            sys_cfg = SystemConfig.get_config()
        except Exception:
            sys_cfg = None

        raw_timeout = (
            getattr(current_user, "ai_request_timeout", None)
            if getattr(current_user, "is_authenticated", False)
            else None
        )
        default_timeout = app.config.get("AI_REQUEST_TIMEOUT", 180)
        try:
            ai_request_timeout = max(
                15, min(600, int(raw_timeout if raw_timeout is not None else default_timeout))
            )
        except (TypeError, ValueError):
            ai_request_timeout = 180

        return {
            "system_config": sys_cfg,
            "drawio_base_url": drawio_base_url,
            "drawio_is_local": drawio_is_local,
            "ai_request_timeout": ai_request_timeout,
        }

    @app.before_request
    def enforce_auth_and_setup():
        from .models import SystemConfig, User

        if request.endpoint == "static" or request.path.startswith("/static/"):
            return None

        config = SystemConfig.get_config()
        user_count = db.session.scalar(db.select(db.func.count(User.id))) or 0

        # Case A: First-run setup required
        if user_count == 0 and not config.setup_completed:
            if request.endpoint not in {"auth.setup", "auth.test_smtp"}:
                return redirect(url_for("auth.setup"))
            return None

        # Case B: Single-User Local Mode
        if not config.allow_separate_accounts:
            if not current_user.is_authenticated:
                local_user = db.session.scalars(
                    db.select(User).order_by(User.id.asc())
                ).first()
                if local_user:
                    login_user(local_user, remember=True)
            if request.endpoint in {"auth.login", "auth.register"}:
                return redirect(url_for("main.home"))
        return None

    from .jobs import start_scheduler
    start_scheduler(app)

    def _wants_json_error() -> bool:
        if request.path.startswith("/api/") or request.is_json:
            return True
        best = request.accept_mimetypes.best_match(["application/json", "text/html"])
        return (
            best == "application/json"
            and request.accept_mimetypes[best] > request.accept_mimetypes["text/html"]
        )

    @app.errorhandler(400)
    def handle_bad_request(err):
        app.logger.warning("[http 400] %s %s", request.method, request.path)
        msg = "Bad request. Please check your input and try again."
        if _wants_json_error():
            return jsonify({"error": True, "msg": msg, "message": msg}), 400
        try:
            return render_template("error.html", error_title="Bad Request", error_message=msg), 400
        except Exception:
            return msg, 400

    @app.errorhandler(403)
    def handle_forbidden(err):
        app.logger.warning("[http 403] %s %s", request.method, request.path)
        msg = "You do not have permission to access this resource."
        if _wants_json_error():
            return jsonify({"error": True, "msg": msg, "message": msg}), 403
        try:
            return render_template("error.html", error_title="Access Denied", error_message=msg), 403
        except Exception:
            return msg, 403

    @app.errorhandler(404)
    def handle_not_found(err):
        msg = "The requested resource was not found."
        if _wants_json_error():
            return jsonify({"error": True, "msg": msg, "message": msg}), 404
        try:
            return render_template("404.html"), 404
        except Exception:
            return msg, 404

    @app.errorhandler(500)
    def handle_internal_error(err):
        app.logger.exception("[http 500] Unhandled error on %s %s: %s", request.method, request.path, err)
        msg = "An unexpected server error occurred. Please try again."
        if _wants_json_error():
            return jsonify({"error": True, "msg": msg, "message": msg}), 500
        try:
            return render_template("error.html", error_title="Server Error", error_message=msg), 500
        except Exception:
            return msg, 500

    return app


@login_manager.user_loader
def load_user(user_id):
    """Reload a User instance from the session user ID for Flask-Login."""
    from .extensions import db
    from .models import User

    try:
        return db.session.get(User, int(user_id))
    except Exception as e:
        logging.getLogger(__name__).error("Failed to load user_id=%s: %s", user_id, e)
        return None