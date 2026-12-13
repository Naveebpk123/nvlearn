"""SQLAlchemy engine, session factory, Base class, and FastAPI DB dependency."""

from pathlib import Path
import sqlite3
from typing import Generator, Optional

from fastapi import Request
from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import StaticPool

from ..config import Config
from .context import current_db_var

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
INSTANCE_DIR = PROJECT_ROOT / "instance"


class Base(DeclarativeBase):
    """Shared declarative base for all NVLearn SQLAlchemy models."""


def resolve_database_url(uri: Optional[str] = None) -> str:
    """Resolve Flask-style relative SQLite URIs (sqlite:///notes.db) to instance/notes.db."""
    raw = uri or Config.SQLALCHEMY_DATABASE_URI
    if not raw.startswith("sqlite:///"):
        return raw

    db_part = raw[len("sqlite:///") :]
    if db_part == ":memory:" or db_part.startswith("file:"):
        return raw

    candidate = Path(db_part)
    if candidate.is_absolute():
        return raw

    INSTANCE_DIR.mkdir(parents=True, exist_ok=True)
    resolved = (INSTANCE_DIR / candidate).resolve()
    return f"sqlite:///{resolved.as_posix()}"


@event.listens_for(Engine, "connect")
def _set_sqlite_pragma(dbapi_connection, connection_record):
    """Enable WAL mode and a 30s busy timeout on SQLite connections to reduce lock errors."""
    if not isinstance(dbapi_connection, sqlite3.Connection):
        return
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("PRAGMA journal_mode=WAL;")
        cursor.execute("PRAGMA busy_timeout=30000;")
    finally:
        cursor.close()


def create_engine_and_session(
    database_url: Optional[str] = None, *, testing: bool = False
):
    """Build an SQLAlchemy Engine and SessionLocal bound to database_url."""
    resolved_url = resolve_database_url(database_url)
    kwargs: dict = {}
    if resolved_url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
        if testing or resolved_url == "sqlite:///:memory:":
            kwargs["poolclass"] = StaticPool

    eng = create_engine(resolved_url, **kwargs)
    session_factory = sessionmaker(
        autocommit=False,
        autoflush=False,
        expire_on_commit=False,
        bind=eng,
    )
    return eng, session_factory


engine, SessionLocal = create_engine_and_session(Config.SQLALCHEMY_DATABASE_URI)


def get_active_db() -> Optional[Session]:
    """Return the active request/task SQLAlchemy Session from contextvars, if any."""
    return current_db_var.get()


def get_db(request: Request) -> Generator[Session, None, None]:
    """Yield the per-request SQLAlchemy Session (creating one if middleware did not)."""
    existing = getattr(request.state, "db", None)
    if existing is not None:
        yield existing
        return

    session_factory = getattr(request.app.state, "session_factory", SessionLocal)
    db = session_factory()
    token = current_db_var.set(db)
    try:
        yield db
    finally:
        current_db_var.reset(token)
        db.close()
