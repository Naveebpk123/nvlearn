"""Shared pytest fixtures for NVLearn FastAPI test suite."""

import base64
import json

from fastapi.testclient import TestClient
from itsdangerous import TimestampSigner
import pytest

from app import create_app
from app.config import Config
from app.core.database import Base, get_db
from app.core.rate_limit import rate_limiter
from app.core.security import generate_password_hash
from app.models import SystemConfig, User


class TestConfig(Config):
    TESTING = True
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    CSRF_ENABLED = False
    WTF_CSRF_ENABLED = False
    SECRET_KEY = "test-secret-key"


def encode_session_cookie(secret_key: str, data: dict) -> str:
    """Sign a Starlette SessionMiddleware JSON payload."""
    signer = TimestampSigner(str(secret_key))
    encoded = base64.b64encode(json.dumps(data).encode("utf-8"))
    return signer.sign(encoded).decode("utf-8")


def decode_session_cookie(secret_key: str, cookie_val: str | None) -> dict:
    """Decode a signed Starlette SessionMiddleware cookie into a Python dict."""
    if not cookie_val:
        return {}
    signer = TimestampSigner(str(secret_key))
    unsigned = signer.unsign(cookie_val.encode("utf-8"))
    return json.loads(base64.b64decode(unsigned).decode("utf-8"))


def _session_cookie_domain(client: TestClient) -> str:
    """Return the CookieJar domain httpx/http.cookiejar uses for client.base_url."""
    host = client.base_url.host or "testserver"
    return host if "." in host else f"{host}.local"


def get_client_session(client: TestClient) -> dict:
    """Read the current decoded session dictionary from a FastAPI TestClient."""
    raw = client.cookies.get("nvlearn_session", domain=_session_cookie_domain(client))
    if raw is None:
        raw = client.cookies.get("nvlearn_session")
    return decode_session_cookie(TestConfig.SECRET_KEY, raw)


def set_client_session(client: TestClient, data: dict) -> None:
    """Set the signed Starlette session cookie on a FastAPI TestClient."""
    client.cookies.set(
        "nvlearn_session",
        encode_session_cookie(TestConfig.SECRET_KEY, data),
        domain=_session_cookie_domain(client),
    )


def make_client(application) -> TestClient:
    """Create a fresh unauthenticated FastAPI TestClient for an app instance."""
    return TestClient(application, follow_redirects=False)


@pytest.fixture(autouse=True)
def reset_rate_limiter():
    """Ensure rate limiter state is isolated across every test."""
    rate_limiter.reset()
    yield
    rate_limiter.reset()


@pytest.fixture
def app():
    """Create an isolated FastAPI app backed by an in-memory StaticPool SQLite DB."""
    application = create_app(TestConfig)
    Base.metadata.create_all(bind=application.state.engine)

    seed_db = application.state.session_factory()
    try:
        seed_db.add(
            SystemConfig(
                id=1,
                setup_completed=True,
                allow_separate_accounts=True,
                require_email_confirmation=True,
            )
        )
        seed_db.commit()
    finally:
        seed_db.close()

    try:
        yield application
    finally:
        Base.metadata.drop_all(bind=application.state.engine)
        application.state.engine.dispose()


@pytest.fixture
def db(app):
    """Yield an SQLAlchemy Session bound to the test app and override get_db."""
    session = app.state.session_factory()

    def _override_get_db():
        yield session

    app.dependency_overrides[get_db] = _override_get_db
    try:
        yield session
    finally:
        app.dependency_overrides.pop(get_db, None)
        session.close()


@pytest.fixture
def client(app, db):
    """Return an unauthenticated FastAPI TestClient (redirects not followed automatically)."""
    with TestClient(app, follow_redirects=False) as c:
        yield c


@pytest.fixture
def user(db):
    """Create and commit a primary test user."""
    u = User(
        email="test@example.com",
        name="Test User",
        password=generate_password_hash("password123", method="pbkdf2:sha256"),
    )
    db.add(u)
    db.commit()
    db.refresh(u)
    return u


@pytest.fixture
def logged_in_client(app, db, user):
    """Return a FastAPI TestClient with the primary user's session pre-authenticated."""
    with TestClient(app, follow_redirects=False) as c:
        set_client_session(c, {"user_id": user.id})
        yield c


@pytest.fixture
def other_user(db):
    """Create and commit a secondary user for cross-user ownership tests."""
    other = User(
        email="other@example.com",
        name="Other",
        password=generate_password_hash("x", method="pbkdf2:sha256", salt_length=16),
    )
    db.add(other)
    db.commit()
    db.refresh(other)
    return other
