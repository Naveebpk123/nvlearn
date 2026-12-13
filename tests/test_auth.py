from sqlalchemy import select

from app.models import SystemConfig, User
from tests.conftest import get_client_session, make_client


# ── Register ──────────────────────────────────────────────────────────────────


def test_register_page_loads(client):
    response = client.get("/register")
    assert response.status_code == 200


def test_register_with_duplicate_email_shows_error(client, user, monkeypatch):
    monkeypatch.setattr("app.auth.routes.send_email_threaded", lambda *a, **kw: True)
    response = client.post(
        "/register",
        data={
            "name": "Duplicate User",
            "email": user.email,
            "password": "password123",
        },
    )
    assert response.status_code == 200
    assert b"already registered" in response.content


def test_register_with_short_password_shows_error(client, monkeypatch):
    monkeypatch.setattr("app.auth.routes.send_email_threaded", lambda *a, **kw: True)
    response = client.post(
        "/register",
        data={
            "name": "New User",
            "email": "new@example.com",
            "password": "123",
        },
    )
    assert response.status_code == 200
    assert b"at least" in response.content


def test_register_with_valid_data_starts_verification(client, db, monkeypatch):
    monkeypatch.setattr("app.auth.routes.send_email_threaded", lambda *a, **kw: True)
    response = client.post(
        "/register",
        data={
            "name": "New User",
            "email": "new@example.com",
            "password": "password123",
        },
    )
    assert response.status_code == 200
    sess = get_client_session(client)
    assert "pending_register" in sess
    assert sess["pending_register"]["email"] == "new@example.com"

    created = db.scalars(
        select(User).where(User.email == "new@example.com")
    ).one_or_none()
    assert created is None


def test_register_verification_with_correct_code_creates_user(client, db, monkeypatch):
    monkeypatch.setattr("app.auth.routes.send_email_threaded", lambda *a, **kw: True)
    client.post(
        "/register",
        data={
            "name": "New User",
            "email": "new@example.com",
            "password": "password123",
        },
    )
    code = get_client_session(client)["pending_auth_code"]

    response = client.post(
        "/register",
        data={"code": code},
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert b"My Notes" in response.content

    created = db.scalars(
        select(User).where(User.email == "new@example.com")
    ).one_or_none()
    assert created is not None
    assert created.email == "new@example.com"


def test_register_verification_with_wrong_code_shows_error(client, monkeypatch):
    monkeypatch.setattr("app.auth.routes.send_email_threaded", lambda *a, **kw: True)
    client.post(
        "/register",
        data={
            "name": "New User",
            "email": "new@example.com",
            "password": "password123",
        },
    )
    response = client.post("/register", data={"code": "000000"})
    assert response.status_code == 200
    assert b"That verification code is incorrect." in response.content


def test_register_verification_clears_pending_after_success(client, monkeypatch):
    monkeypatch.setattr("app.auth.routes.send_email_threaded", lambda *a, **kw: True)
    client.post(
        "/register",
        data={
            "name": "New User",
            "email": "new@example.com",
            "password": "password123",
        },
    )
    code = get_client_session(client)["pending_auth_code"]

    client.post("/register", data={"code": code}, follow_redirects=True)
    sess = get_client_session(client)
    assert sess.get("pending_register") is None
    assert sess.get("pending_auth_code") is None


# ── Login ─────────────────────────────────────────────────────────────────────


def test_login_page_loads(client):
    response = client.get("/login")
    assert response.status_code == 200


def test_login_with_wrong_password_shows_error(client, user, monkeypatch):
    monkeypatch.setattr("app.auth.routes.send_email_threaded", lambda *a, **kw: True)
    response = client.post(
        "/login",
        data={"email": user.email, "password": "wrongpassword"},
    )
    assert response.status_code == 200
    assert b"Incorrect login credentials." in response.content


def test_login_with_unknown_email_shows_error(client, monkeypatch):
    monkeypatch.setattr("app.auth.routes.send_email_threaded", lambda *a, **kw: True)
    response = client.post(
        "/login",
        data={"email": "nobody@example.com", "password": "password123"},
    )
    assert response.status_code == 200
    assert b"Incorrect login credentials." in response.content


def test_login_with_valid_credentials_sends_verification_email(
    client, user, monkeypatch
):
    monkeypatch.setattr("app.auth.routes.send_email_threaded", lambda *a, **kw: True)
    response = client.post(
        "/login",
        data={"email": user.email, "password": "password123"},
    )
    assert response.status_code == 200
    sess = get_client_session(client)
    assert "pending_login" in sess
    assert sess["pending_login"]["user_id"] == user.id


def test_login_verification_with_correct_code_logs_user_in(client, user, monkeypatch):
    monkeypatch.setattr("app.auth.routes.send_email_threaded", lambda *a, **kw: True)
    client.post(
        "/login",
        data={"email": user.email, "password": "password123"},
    )
    code = get_client_session(client)["pending_auth_code"]

    response = client.post(
        "/login",
        data={"code": code},
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert b"My Notes" in response.content

    notes_response = client.get("/notes")
    assert notes_response.status_code == 200


def test_login_verification_with_wrong_code_shows_error(client, user, monkeypatch):
    monkeypatch.setattr("app.auth.routes.send_email_threaded", lambda *a, **kw: True)
    client.post(
        "/login",
        data={"email": user.email, "password": "password123"},
    )
    response = client.post("/login", data={"code": "000000"})
    assert response.status_code == 200
    assert b"That verification code is incorrect." in response.content


# ── Logout ────────────────────────────────────────────────────────────────────


def test_logout_clears_session(logged_in_client):
    response = logged_in_client.post("/logout")
    data = response.json()
    assert data[1] == "success"

    notes_response = logged_in_client.get("/notes")
    assert notes_response.status_code == 302
    assert "/login" in notes_response.headers["location"]


def test_logout_requires_login(client):
    response = client.post("/logout")
    assert response.status_code == 302
    assert "/login" in response.headers["location"]

    api_resp = client.post("/logout", headers={"X-Requested-With": "fetch"})
    assert api_resp.status_code == 401


# ── First-Run Setup, Single-User Local Mode, & Conditional OTP ────────────────


def _reset_to_fresh_setup(db):
    cfg = db.get(SystemConfig, 1)
    cfg.setup_completed = False
    cfg.allow_separate_accounts = False
    cfg.require_email_confirmation = True
    db.commit()


def test_first_run_redirects_to_setup(client, db):
    _reset_to_fresh_setup(db)
    resp = client.get("/notes")
    assert resp.status_code == 302
    assert "/setup" in resp.headers["location"]


def test_setup_single_user_local_mode_and_autologin(app, client, db):
    _reset_to_fresh_setup(db)
    resp = client.post(
        "/setup",
        data={"local_username": "Naveen"},
        follow_redirects=False,
    )
    assert resp.status_code == 303
    assert resp.headers["location"].endswith("/")

    local_user = db.scalars(select(User)).one()
    assert local_user.name == "Naveen"
    assert local_user.email == "local@nvlearn.local"
    assert local_user.is_admin is True

    # New unauthenticated client auto-logs into single-user local mode
    fresh_client = make_client(app)
    notes_resp = fresh_client.get("/notes")
    assert notes_resp.status_code == 200

    # /login and /register redirect to /
    assert fresh_client.get("/login").status_code == 302
    assert fresh_client.get("/register").status_code == 302


def test_multi_user_without_email_confirmation_skips_otp(app, client, db):
    _reset_to_fresh_setup(db)
    resp = client.post(
        "/setup",
        data={
            "allow_separate_accounts": "on",
            "username": "Admin",
            "email": "admin@example.com",
            "password": "password123",
            "confirm_password": "password123",
        },
        follow_redirects=False,
    )
    assert resp.status_code == 303

    # Register another user without OTP
    client2 = make_client(app)
    reg_resp = client2.post(
        "/register",
        data={
            "name": "Second User",
            "email": "second@example.com",
            "password": "password123",
        },
        follow_redirects=False,
    )
    assert reg_resp.status_code == 303
    created = db.scalars(
        select(User).where(User.email == "second@example.com")
    ).one_or_none()
    assert created is not None

    # Login without OTP
    client3 = make_client(app)
    login_resp = client3.post(
        "/login",
        data={"email": "second@example.com", "password": "password123"},
        follow_redirects=False,
    )
    assert login_resp.status_code == 303
    assert client3.get("/notes").status_code == 200


def test_setup_test_smtp_endpoint(client, db, monkeypatch):
    _reset_to_fresh_setup(db)
    monkeypatch.setattr(
        "app.auth.routes.test_smtp_connection",
        lambda email, pw: (True, "SMTP connection verified."),
    )
    resp = client.post(
        "/setup/test-smtp",
        json={"smtp_email": "test@gmail.com", "smtp_app_password": "abcd"},
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "success"


def test_csrf_enforced_when_enabled(app, client, user):
    import re

    app.state.config.CSRF_ENABLED = True
    try:
        bad = client.post(
            "/login",
            data={"email": user.email, "password": "wrongpassword"},
        )
        assert bad.status_code == 400

        login_page = client.get("/login")
        match = re.search(
            r'<input[^>]*name="csrf_token"[^>]*value="([^"]+)"',
            login_page.text,
        )
        assert match is not None
        ok = client.post(
            "/login",
            data={
                "csrf_token": match.group(1),
                "email": user.email,
                "password": "wrongpassword",
            },
        )
        assert ok.status_code == 200
        assert b"Incorrect login credentials." in ok.content
    finally:
        app.state.config.CSRF_ENABLED = False
