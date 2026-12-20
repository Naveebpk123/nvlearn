"""Unit and integration tests for the Sliding Window Counter rate limiter."""

from io import BytesIO

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.ai import routes as ai_routes
from app.core import rate_limit as rl_mod
from app.core.rate_limit import SlidingWindowCounterLimiter
from app.models import ChatMessage, ChatSession, Diagram, Note
from tests.conftest import get_client_session, set_client_session


# ── Unit tests (monkeypatching time.monotonic) ───────────────────────────────


def test_sliding_window_weighted_overlap_and_retry_after(monkeypatch):
    limiter = SlidingWindowCounterLimiter()
    now = [60.0]  # window 1 (60..120)
    monkeypatch.setattr(rl_mod.time, "monotonic", lambda: now[0])

    # 6 requests in window 1
    for _ in range(6):
        allowed, retry = limiter.check("k1", max_requests=10, window_seconds=60)
        assert allowed is True
        assert retry == 0

    # Advance to 2:20 (140.0 -> window 2, elapsed=20, weight=40/60=2/3)
    now[0] = 140.0
    # 4 requests in window 2: before 5th, estimated = 6*(2/3)+4 = 8.0 < 10 -> allowed
    for i in range(5):
        allowed, _ = limiter.check("k1", max_requests=10, window_seconds=60)
        assert allowed is True, f"request {i + 1} in window 2 should be allowed"

    # Simulate curr=8 in a fresh key at 2:20 to check exact Retry-After == 21s
    limiter._buckets["k2"] = (2, 6, 8, 60)

    # Next request: estimated = 6*(2/3)+8 = 12.0 >= 10 -> blocked, retry_after == 21
    allowed, retry = limiter.check("k2", max_requests=10, window_seconds=60)
    assert allowed is False
    assert retry == 21


def test_sliding_window_boundary_smoothing(monkeypatch):
    limiter = SlidingWindowCounterLimiter()
    now = [119.0]  # 1:59 (window 1, elapsed=59)
    monkeypatch.setattr(rl_mod.time, "monotonic", lambda: now[0])

    for _ in range(10):
        allowed, _ = limiter.check("burst", max_requests=10, window_seconds=60)
        assert allowed is True

    # 2:01 (121.0 -> window 2, elapsed=1, weight=59/60): prev=10 carries 9.83 weight
    now[0] = 121.0
    allowed1, _ = limiter.check("burst", max_requests=10, window_seconds=60)
    assert allowed1 is True  # 9.83 + 0 < 10 -> curr becomes 1
    allowed2, retry2 = limiter.check("burst", max_requests=10, window_seconds=60)
    assert allowed2 is False  # 9.83 + 1 = 10.83 >= 10 -> blocked!
    assert retry2 >= 1


def test_sliding_window_shift_and_blocked_does_not_increment(monkeypatch):
    limiter = SlidingWindowCounterLimiter()
    now = [0.0]
    monkeypatch.setattr(rl_mod.time, "monotonic", lambda: now[0])

    for _ in range(3):
        assert limiter.check("k", max_requests=3, window_seconds=60)[0] is True

    # Blocked attempts must NOT increment curr_count
    for _ in range(5):
        allowed, _ = limiter.check("k", max_requests=3, window_seconds=60)
        assert allowed is False
    assert limiter._buckets["k"][2] == 3

    # Advance 1 window -> curr shifts to prev (prev=3, curr=0)
    now[0] = 60.0
    allowed, _ = limiter.check("k", max_requests=3, window_seconds=60)
    assert allowed is False  # 3 * 1.0 + 0 >= 3

    # Advance 2+ windows -> both reset to 0
    now[0] = 240.0
    allowed, _ = limiter.check("k", max_requests=3, window_seconds=60)
    assert allowed is True


def test_sliding_window_cleanup_evicts_expired_keys(monkeypatch):
    limiter = SlidingWindowCounterLimiter()
    now = [0.0]
    monkeypatch.setattr(rl_mod.time, "monotonic", lambda: now[0])

    limiter.check("stale-ip", max_requests=5, window_seconds=60)
    assert "stale-ip" in limiter._buckets

    # Advance 2+ windows and trigger cleanup interval
    now[0] = 200.0
    for i in range(SlidingWindowCounterLimiter._CLEANUP_INTERVAL):
        limiter.check(f"active-{i % 2}", max_requests=500, window_seconds=60)

    assert "stale-ip" not in limiter._buckets


# ── Route integration tests ──────────────────────────────────────────────────


def test_login_combo_and_ip_rate_limits(client, user):
    # 5 attempts on Email A -> 6th is 429 with Retry-After
    for _ in range(5):
        res = client.post(
            "/login",
            data={"email": user.email, "password": "wrong-password"},
        )
        assert res.status_code == 200

    blocked = client.post(
        "/login",
        data={"email": user.email, "password": "wrong-password"},
    )
    assert blocked.status_code == 429
    assert int(blocked.headers["Retry-After"]) >= 1

    # Email B from the same IP is still allowed until IP cap (20 / 300s)
    res_other = client.post(
        "/login",
        data={"email": "email_b@example.com", "password": "wrong-password"},
    )
    assert res_other.status_code == 200

    # Exhaust remaining IP cap across distinct emails (5 + 1 = 6 used so far; 14 more allowed)
    for i in range(14):
        r = client.post(
            "/login",
            data={"email": f"u{i}@example.com", "password": "wrong-password"},
        )
        assert r.status_code == 200

    ip_blocked = client.post(
        "/login",
        data={"email": "final@example.com", "password": "wrong-password"},
    )
    assert ip_blocked.status_code == 429
    assert int(ip_blocked.headers["Retry-After"]) >= 1


def test_otp_rate_limit_and_five_wrong_guesses_invalidates_otp(client, user):
    set_client_session(
        client,
        {
            "pending_login": {"user_id": user.id},
            "pending_auth_code": "123456",
            "pending_auth_expires_at": 9999999999.0,
            "pending_auth_email": user.email,
            "pending_auth_attempts": 0,
        },
    )

    # 5 wrong guesses invalidate the active OTP in session
    for _ in range(5):
        res = client.post("/login", data={"code": "000000"})
        assert res.status_code == 200

    sess_after = get_client_session(client)
    assert "pending_auth_code" not in sess_after
    assert "pending_login" not in sess_after

    # Re-seed a fresh OTP on the same IP + email: 6th attempt in 600s is 429
    set_client_session(
        client,
        {
            "pending_login": {"user_id": user.id},
            "pending_auth_code": "654321",
            "pending_auth_expires_at": 9999999999.0,
            "pending_auth_email": user.email,
            "pending_auth_attempts": 0,
        },
    )
    blocked = client.post("/login", data={"code": "654321"})
    assert blocked.status_code == 429
    assert int(blocked.headers["Retry-After"]) >= 1


def test_ai_response_rate_limit_ndjson_empty_prompt_and_user_isolation(
    app, logged_in_client, other_user, monkeypatch
):
    monkeypatch.setattr(
        ai_routes,
        "ask_intent_router",
        lambda *args, **kwargs: {"action": ["chat"], "content": ["Hi"]},
    )

    # Empty prompts must not consume quota
    for _ in range(20):
        empty_res = logged_in_client.post("/ai-response", json={"contents": []})
        assert empty_res.status_code == 200

    # 15 non-empty prompts succeed
    for i in range(15):
        ok_res = logged_in_client.post(
            "/ai-response",
            headers={"Accept": "application/x-ndjson"},
            json={"contents": [{"role": "user", "contents": f"hi {i}"}]},
        )
        assert ok_res.status_code == 200

    # 16th returns HTTP 429 JSON + Retry-After even with Accept: application/x-ndjson
    limited = logged_in_client.post(
        "/ai-response",
        headers={"Accept": "application/x-ndjson"},
        json={"contents": [{"role": "user", "contents": "one too many"}]},
    )
    assert limited.status_code == 429
    assert int(limited.headers["Retry-After"]) >= 1
    body = limited.json()
    assert "retry_after" in body and body["retry_after"] >= 1
    assert "error" in body

    # Other user is NOT blocked
    with TestClient(app, follow_redirects=False) as other_client:
        set_client_session(other_client, {"user_id": other_user.id})
        other_res = other_client.post(
            "/ai-response",
            json={"contents": [{"role": "user", "contents": "hello"}]},
        )
        assert other_res.status_code == 200


def test_upload_rate_limit_blocks_before_ocr_or_db_write(
    logged_in_client, db, user, monkeypatch
):
    ocr_calls = 0

    def spy_extract(imgs):
        nonlocal ocr_calls
        ocr_calls += 1
        return []

    monkeypatch.setattr("app.uploads.routes.extract_images_regions", spy_extract)
    monkeypatch.setattr("app.uploads.routes.format_note_content", lambda md, uid: md)
    monkeypatch.setattr("app.uploads.routes.upsert_note_vector", lambda note: None)

    for _ in range(5):
        res = logged_in_client.post(
            "/upload_note_file",
            files=[("files", ("p.png", BytesIO(b"fake-img"), "image/png"))],
        )
        assert res.status_code == 200

    assert ocr_calls == 5

    blocked = logged_in_client.post(
        "/upload_note_file",
        files=[("files", ("p.png", BytesIO(b"fake-img"), "image/png"))],
    )
    assert blocked.status_code == 429
    assert int(blocked.headers["Retry-After"]) >= 1
    assert ocr_calls == 5  # did not run OCR on blocked request
    assert len(db.scalars(select(Note).where(Note.user_id == user.id)).all()) == 5
    assert len(db.scalars(select(Diagram).where(Diagram.user_id == user.id)).all()) == 0


def test_rate_limit_and_errors_do_not_persist_chat_messages(
    logged_in_client, db, user, monkeypatch
):
    session = ChatSession(user_id=user.id, title="Existing Chat")
    db.add(session)
    db.flush()
    db.add(ChatMessage(session_id=session.id, role="user", content="Prior question"))
    db.add(ChatMessage(session_id=session.id, role="assistant", content="<p>Prior answer</p>"))
    db.commit()

    # 1. Simulated AI error must create 0 new ChatMessage rows
    monkeypatch.setattr(
        ai_routes,
        "ask_intent_router",
        lambda *args, **kwargs: {
            "error": True,
            "type": "api_error",
            "msg": "Temporary provider error",
        },
    )
    err_res = logged_in_client.post(
        "/ai-response",
        json={
            "session_id": session.id,
            "contents": [{"role": "user", "contents": "Failed prompt"}],
        },
    )
    assert err_res.status_code == 200
    assert "Temporary provider error" in err_res.json()["chat"]
    msgs = db.scalars(
        select(ChatMessage).where(ChatMessage.session_id == session.id)
    ).all()
    assert len(msgs) == 2

    # 2. Simulated 504 timeout must create 0 new ChatMessage rows
    monkeypatch.setattr(
        ai_routes,
        "ask_intent_router",
        lambda *args, **kwargs: {
            "error": True,
            "type": "timeout",
            "msg": "Timed out",
        },
    )
    to_res = logged_in_client.post(
        "/ai-response",
        headers={"Accept": "application/x-ndjson"},
        json={
            "session_id": session.id,
            "contents": [{"role": "user", "contents": "Timeout prompt"}],
        },
    )
    assert to_res.status_code == 200
    msgs = db.scalars(
        select(ChatMessage).where(ChatMessage.session_id == session.id)
    ).all()
    assert len(msgs) == 2

    # 3. Exhaust remaining AI quota (2 used -> 13 left) and verify 429 creates 0 ChatMessages
    monkeypatch.setattr(
        ai_routes,
        "ask_intent_router",
        lambda *args, **kwargs: {"action": ["chat"], "content": ["Ok"]},
    )
    for _ in range(13):
        assert (
            logged_in_client.post(
                "/ai-response",
                json={"contents": [{"role": "user", "contents": "ok"}]},
            ).status_code
            == 200
        )

    rl_res = logged_in_client.post(
        "/ai-response",
        json={
            "session_id": session.id,
            "contents": [{"role": "user", "contents": "Blocked prompt"}],
        },
    )
    assert rl_res.status_code == 429
    msgs = db.scalars(
        select(ChatMessage).where(ChatMessage.session_id == session.id)
    ).all()
    assert len(msgs) == 2
    assert [m.content for m in msgs] == ["Prior question", "<p>Prior answer</p>"]
