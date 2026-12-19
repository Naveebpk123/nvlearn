from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai import routes as ai_routes
from app.models import Note, User
from tests.conftest import get_client_session


# ── Auth guard ────────────────────────────────────────────────────────────────


def test_ai_chat_requires_login(client):
    response = client.get("/ai-chat")
    assert response.status_code == 302
    assert "/login" in response.headers["location"]


def test_ai_chat_loads_for_logged_in_user(logged_in_client):
    response = logged_in_client.get("/ai-chat")
    assert response.status_code == 200
    assert b"Test User" in response.content


def test_ai_response_requires_login(client):
    response = client.post("/ai-response", json={"contents": []})
    assert response.status_code == 401


# ── Chat action ───────────────────────────────────────────────────────────────


def test_ai_response_chat_returns_html(logged_in_client, monkeypatch):
    monkeypatch.setattr(
        ai_routes,
        "build_ai_instructions",
        lambda **kwargs: [{"action": "chat", "content": "<p>Hello</p>"}],
    )
    response = logged_in_client.post("/ai-response", json={"contents": []})
    assert response.status_code == 200
    assert response.json() == {
        "chat": "<p>Hello</p>",
        "flashcard_id": None,
        "quiz_id": None,
        "mermaid_notes": [],
        "session_id": None,
    }


def test_ai_response_chat_does_not_create_note(logged_in_client, db, user, monkeypatch):
    monkeypatch.setattr(
        ai_routes,
        "build_ai_instructions",
        lambda **kwargs: [{"action": "chat", "content": "<p>Hello</p>"}],
    )
    response = logged_in_client.post("/ai-response", json={"contents": []})
    assert response.status_code == 200
    notes = db.scalars(select(Note).where(Note.user_id == user.id)).all()
    assert len(notes) == 0


# ── Create-note action ────────────────────────────────────────────────────────


def test_ai_response_create_note_creates_note_for_user(
    logged_in_client, db, user, monkeypatch
):
    monkeypatch.setattr(
        ai_routes,
        "build_ai_instructions",
        lambda **kwargs: [
            {
                "action": "create_note",
                "content": {
                    "title": "AI Study Note",
                    "content": "# AI Study Note",
                    "html_content": "<h1>AI Study Note</h1>",
                    "meta_data": {},
                },
            }
        ],
    )
    monkeypatch.setattr(ai_routes, "upsert_note_vector", lambda note: None)

    response = logged_in_client.post("/ai-response", json={"contents": []})
    assert response.status_code == 200
    note = db.scalars(
        select(Note).where(Note.user_id == user.id, Note.title == "AI Study Note")
    ).one_or_none()
    assert note is not None
    assert note.md_content == "# AI Study Note"


def test_ai_response_create_note_records_in_response(
    logged_in_client, monkeypatch
):
    monkeypatch.setattr(
        ai_routes,
        "build_ai_instructions",
        lambda **kwargs: [
            {
                "action": "create_note",
                "content": {
                    "title": "AI Study Note",
                    "content": "# AI Study Note",
                    "html_content": "<h1>AI Study Note</h1>",
                    "meta_data": {},
                },
            }
        ],
    )
    monkeypatch.setattr(ai_routes, "upsert_note_vector", lambda note: None)

    response = logged_in_client.post("/ai-response", json={"contents": []})
    assert response.status_code == 200
    data = response.json()
    assert "Made new note" in data["chat"]
    assert "AI Study Note" in data["chat"]


# ── Errors ────────────────────────────────────────────────────────────────────


def test_ai_response_handles_router_error(logged_in_client, monkeypatch):
    monkeypatch.setattr(
        ai_routes,
        "build_ai_instructions",
        lambda **kwargs: [
            {
                "action": "error",
                "content": {"error": True, "type": "api_error", "msg": "router failed"},
            }
        ],
    )
    response = logged_in_client.post("/ai-response", json={"contents": []})
    assert response.status_code == 200
    data = response.json()
    assert "router failed" in data["chat"]


def test_ai_response_handles_rate_limit_sets_cooldown(logged_in_client, monkeypatch):
    monkeypatch.setattr(
        ai_routes,
        "build_ai_instructions",
        lambda **kwargs: [
            {
                "action": "error",
                "content": {
                    "error": True,
                    "type": "rate_limit",
                    "msg": "rate limit hit",
                },
            }
        ],
    )
    response = logged_in_client.post("/ai-response", json={"contents": []})
    assert response.status_code == 200
    sess = get_client_session(logged_in_client)
    assert "note_action_cooldown_until" in sess


def test_ai_response_handles_gemini_error(logged_in_client, db, user, monkeypatch):
    note = Note(
        title="Sample Note",
        md_content="Some content",
        html_content="<p>Some content</p>",
        in_bin=False,
        user_id=user.id,
        meta_data={},
    )
    db.add(note)
    db.commit()

    monkeypatch.setattr(
        ai_routes,
        "build_ai_instructions",
        lambda **kwargs: [{"action": "note_action", "content": "summarize"}],
    )
    monkeypatch.setattr(
        ai_routes, "get_notes_for_action", lambda *args, **kwargs: ([note], None, False)
    )
    monkeypatch.setattr(
        ai_routes, "chunk_notes_content", lambda notes, user_id=None, db=None: ["Some content"]
    )
    monkeypatch.setattr(
        ai_routes,
        "ask_gemini",
        lambda **kwargs: {"error": True, "type": "api_error", "msg": "gemini failed"},
    )

    response = logged_in_client.post("/ai-response", json={"contents": []})
    assert response.status_code == 200
    data = response.json()
    assert "gemini failed" in data["chat"]


# ── BYOK & Missing API Key Handling ───────────────────────────────────────────


def test_ai_chat_shows_warning_banner_when_no_api_key(logged_in_client):
    resp = logged_in_client.get("/ai-chat")
    assert resp.status_code == 200
    assert b"No AI API key configured" in resp.content
    assert b"Note &amp; Study Engine" in resp.content
    assert b"Intent Router" in resp.content
    assert b"/settings/#ai" in resp.content
    assert b'id="user-input"' in resp.content
    assert b"disabled" in resp.content


def test_ai_chat_hides_warning_banner_when_user_has_gemini_key(
    logged_in_client, db, user
):
    from app.settings.crypto import encrypt_secret

    user.note_ai_provider = "gemini"
    user.note_gemini_key_encrypted = encrypt_secret("AIza-fake-key-1234")
    user.router_ai_provider = "gemini"
    user.router_gemini_key_encrypted = encrypt_secret("AIza-fake-router-1234")
    db.commit()

    resp = logged_in_client.get("/ai-chat")
    assert resp.status_code == 200
    assert b"No AI API key configured" not in resp.content


def test_ai_response_returns_400_json_when_missing_api_key(logged_in_client):
    resp = logged_in_client.post(
        "/ai-response",
        json={"contents": [{"role": "user", "contents": "Hello"}]},
    )
    assert resp.status_code == 400
    data = resp.json()
    assert data["status"] == "error"
    assert data["redirect"] == "/settings#ai"


def test_settings_openai_compatible_fetch_save_test_remove(
    logged_in_client, db, user, monkeypatch
):
    from types import SimpleNamespace
    import requests as req_lib

    page_resp = logged_in_client.get("/settings/")
    assert page_resp.status_code == 200
    assert b"OpenAI-Compatible" in page_resp.content
    assert b"noteOaiBaseUrlInput" in page_resp.content

    def fake_get(url, headers=None, timeout=None):
        assert url == "http://localhost:11434/v1/models"
        return SimpleNamespace(
            status_code=200,
            raise_for_status=lambda: None,
            json=lambda: {"data": [{"id": "llama3.2"}, {"id": "qwen2.5:14b"}]},
        )

    monkeypatch.setattr(req_lib, "get", fake_get)

    fetch_resp = logged_in_client.post(
        "/settings/fetch-role-models",
        json={
            "role": "note",
            "provider": "openai_compatible",
            "base_url": "http://localhost:11434/v1",
        },
    )
    assert fetch_resp.status_code == 200
    fetch_data = fetch_resp.json()
    assert fetch_data["ok"] is True
    assert [m["id"] for m in fetch_data["models"]] == ["llama3.2", "qwen2.5:14b"]

    save_resp = logged_in_client.post(
        "/settings/save-ai-role",
        json={
            "role": "note",
            "provider": "openai_compatible",
            "oai_base_url": "http://localhost:11434/v1/",
            "model": "llama3.2",
            "oai_api_key": "",
        },
    )
    assert save_resp.status_code == 200
    save_data = save_resp.json()
    assert save_data["status"] == "success"
    assert save_data["model"] == "llama3.2"

    db.refresh(user)
    assert user.note_ai_provider == "openai_compatible"
    assert user.note_oai_base_url == "http://localhost:11434/v1"
    assert user.note_ai_model == "llama3.2"
    assert user.note_oai_key_encrypted is None

    monkeypatch.setattr(
        "ai_service._ask_openai_compatible",
        lambda *args, **kwargs: "OK",
    )
    test_resp = logged_in_client.post(
        "/settings/test-ai-role",
        json={"role": "note", "provider": "openai_compatible"},
    )
    assert test_resp.status_code == 200
    assert test_resp.json()["status"] == "success"

    remove_resp = logged_in_client.post(
        "/settings/remove-ai-role",
        json={"role": "note"},
    )
    assert remove_resp.status_code == 200
    db.refresh(user)
    assert user.note_oai_base_url is None
    assert user.note_ai_model is None
    assert user.note_oai_key_encrypted is None


def test_settings_ai_response_timeout_save_and_validation(logged_in_client, db, user):
    page_resp = logged_in_client.get("/settings/")
    assert page_resp.status_code == 200
    assert b'id="ai-request-timeout"' in page_resp.content
    assert b'id="ai-context-window"' in page_resp.content
    assert b"window.NVLEARN_AI_TIMEOUT_SECONDS" in page_resp.content

    bad_resp = logged_in_client.post(
        "/settings/save-ai-preferences",
        json={
            "auto_metadata_enabled": True,
            "custom_ai_instructions": "",
            "default_practice_count": 10,
            "ai_request_timeout": 5,
            "ai_context_window": 16384,
        },
    )
    assert bad_resp.status_code == 400

    bad_ctx_resp = logged_in_client.post(
        "/settings/save-ai-preferences",
        json={
            "auto_metadata_enabled": True,
            "custom_ai_instructions": "",
            "default_practice_count": 10,
            "ai_request_timeout": 300,
            "ai_context_window": 1024,
        },
    )
    assert bad_ctx_resp.status_code == 400

    ok_resp = logged_in_client.post(
        "/settings/save-ai-preferences",
        json={
            "auto_metadata_enabled": True,
            "custom_ai_instructions": "",
            "default_practice_count": 10,
            "ai_request_timeout": 300,
            "ai_context_window": 16384,
        },
    )
    assert ok_resp.status_code == 200
    payload = ok_resp.json()
    assert payload["ai_request_timeout"] == 300
    assert payload["ai_context_window"] == 16384
    db.refresh(user)
    assert user.ai_request_timeout == 300
    assert user.ai_context_window == 16384

    chat_resp = logged_in_client.get("/ai-chat")
    assert chat_resp.status_code == 200
    assert b"window.NVLEARN_AI_TIMEOUT_SECONDS = 300;" in chat_resp.content


def test_settings_test_ai_role_gemini_succeeds(logged_in_client, monkeypatch):
    from types import SimpleNamespace

    class FakeModels:
        def list(self):
            return [
                SimpleNamespace(
                    name="models/gemini-2.5-flash",
                    supported_actions=["generateContent"],
                )
            ]

        def generate_content(self, model, contents, config=None):
            assert model == "gemini-2.5-flash"
            return SimpleNamespace(text="OK")

    class FakeClient:
        def __init__(self, api_key=None):
            self.models = FakeModels()

    monkeypatch.setattr("app.settings.routes.genai.Client", FakeClient)

    resp = logged_in_client.post(
        "/settings/test-ai-role",
        json={
            "role": "note",
            "provider": "gemini",
            "gemini_api_key": "AIza-fake-gemini-key",
            "model": "auto",
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "success"
    assert "gemini-2.5-flash" in data["message"]


def test_settings_endpoints_mask_raw_exceptions(logged_in_client, monkeypatch):
    import ai_service
    import app.settings.routes as settings_routes

    sensitive = r"ImportError: cannot import '_x' from C:\Users\secret\nvlearn\ai_service.py"

    def raise_sensitive(*args, **kwargs):
        raise RuntimeError(sensitive)

    monkeypatch.setattr(ai_service, "fetch_provider_models", raise_sensitive)
    fetch_resp = logged_in_client.post(
        "/settings/fetch-role-models",
        json={
            "role": "note",
            "provider": "openai_compatible",
            "base_url": "http://localhost:11434/v1",
        },
    )
    assert fetch_resp.status_code == 400
    fetch_data = fetch_resp.json()
    assert fetch_data["ok"] is False
    assert "ImportError" not in fetch_data["error"]
    assert "C:\\Users" not in fetch_data["error"]
    assert "secret" not in fetch_data["error"]

    class BrokenClient:
        def __init__(self, api_key=None):
            raise RuntimeError(sensitive)

    monkeypatch.setattr(settings_routes.genai, "Client", BrokenClient)
    gem_resp = logged_in_client.post(
        "/settings/test-ai-role",
        json={
            "role": "note",
            "provider": "gemini",
            "gemini_api_key": "AIza-broken-key",
        },
    )
    assert gem_resp.status_code == 400
    gem_msg = gem_resp.json()["message"]
    assert "ImportError" not in gem_msg
    assert "C:\\Users" not in gem_msg
    assert "Connection test failed" in gem_msg

    monkeypatch.setattr(settings_routes.requests, "post", raise_sensitive)
    cf_resp = logged_in_client.post(
        "/settings/test-ai-role",
        json={
            "role": "note",
            "provider": "cloudflare",
            "cf_account_id": "acct-123",
            "cf_api_token": "tok-123",
        },
    )
    assert cf_resp.status_code == 400
    cf_msg = cf_resp.json()["message"]
    assert "ImportError" not in cf_msg
    assert "C:\\Users" not in cf_msg
    assert "Connection test failed" in cf_msg

    monkeypatch.setattr(ai_service, "_ask_openai_compatible", raise_sensitive)
    oai_resp = logged_in_client.post(
        "/settings/test-ai-role",
        json={
            "role": "note",
            "provider": "openai_compatible",
            "oai_base_url": "http://localhost:11434/v1",
            "model": "llama3.2",
        },
    )
    assert oai_resp.status_code == 400
    oai_msg = oai_resp.json()["message"]
    assert "ImportError" not in oai_msg
    assert "C:\\Users" not in oai_msg
    assert "Connection test failed" in oai_msg

    not_found_api = logged_in_client.get("/api/nonexistent-endpoint")
    assert not_found_api.status_code == 404
    assert not_found_api.json()["error"] is True


# ── Break Reminders ───────────────────────────────────────────────────────────


def test_save_break_preferences_requires_login(client):
    resp = client.post("/settings/save-break-preferences", json={})
    assert resp.status_code == 401


def test_save_break_preferences_persists_and_renders_overlay(logged_in_client, db, user):
    resp = logged_in_client.post(
        "/settings/save-break-preferences",
        json={
            "break_enabled": False,
            "break_interval_minutes": 45,
            "break_duration_minutes": 5,
            "break_sound_enabled": False,
        },
    )
    assert resp.status_code == 200
    payload = resp.json()
    assert payload == {
        "ok": True,
        "breaks": {
            "enabled": False,
            "intervalMinutes": 45,
            "durationMinutes": 5,
            "soundEnabled": False,
        },
    }

    db.refresh(user)
    assert user.break_enabled is False
    assert user.break_interval_minutes == 45
    assert user.break_duration_minutes == 5
    assert user.break_sound_enabled is False

    chat_page = logged_in_client.get("/ai-chat")
    assert chat_page.status_code == 200
    assert b'id="nvlearn-break-overlay"' in chat_page.content
    assert b"window.NVLEARN_BREAK_CONFIG" in chat_page.content
    assert b"/settings/#breaks" in chat_page.content
    assert b"intervalMinutes: 45" in chat_page.content

    settings_page = logged_in_client.get("/settings/")
    assert settings_page.status_code == 200
    assert b'id="saveBreakPrefsBtn"' in settings_page.content
    assert b'value="45"' in settings_page.content
    assert b'value="5"' in settings_page.content


def test_break_overlay_not_rendered_on_auth_routes(client, logged_in_client):
    anon_login = client.get("/login")
    assert anon_login.status_code == 200
    assert b"nvlearn-break-overlay" not in anon_login.content
    assert b"NVLEARN_BREAK_CONFIG" not in anon_login.content

    authed_login = logged_in_client.get("/login")
    assert b"nvlearn-break-overlay" not in authed_login.content
    assert b"NVLEARN_BREAK_CONFIG" not in authed_login.content


def test_save_break_preferences_validation_and_error_masking(logged_in_client, monkeypatch):
    bad_interval = logged_in_client.post(
        "/settings/save-break-preferences",
        json={"break_interval_minutes": 3, "break_duration_minutes": 1},
    )
    assert bad_interval.status_code == 400
    assert bad_interval.json()["ok"] is False

    bad_bool = logged_in_client.post(
        "/settings/save-break-preferences",
        json={"break_interval_minutes": True, "break_duration_minutes": 1},
    )
    assert bad_bool.status_code == 400

    bad_duration = logged_in_client.post(
        "/settings/save-break-preferences",
        json={"break_interval_minutes": 25, "break_duration_minutes": 60},
    )
    assert bad_duration.status_code == 400
    assert bad_duration.json()["ok"] is False

    def boom(self):
        raise RuntimeError("sqlite3.OperationalError: C:\\secret\\notes.db locked")

    monkeypatch.setattr(Session, "commit", boom)
    db_err = logged_in_client.post(
        "/settings/save-break-preferences",
        json={"break_interval_minutes": 25, "break_duration_minutes": 1},
    )
    assert db_err.status_code == 500
    err_payload = db_err.json()
    assert err_payload["ok"] is False
    assert "sqlite3" not in err_payload["error"]
    assert "C:\\secret" not in err_payload["error"]
    assert "Could not save break settings" in err_payload["error"]


# ── Per-action timeout, NDJSON progress, and cancellation ─────────────────────


def test_ai_response_ndjson_per_action_progress_and_reset(
    logged_in_client, db, user, monkeypatch
):
    import json
    import time
    from app.models import Flashcard

    monkeypatch.setattr(ai_routes, "upsert_note_vector", lambda note: None)
    monkeypatch.setattr(
        ai_routes,
        "ask_intent_router",
        lambda *args, **kwargs: {
            "action": ["create_note", "create_flashcards"],
            "content": ["Topic A", "Topic A"],
        },
    )

    def fake_ask_gemini(*, action, **kwargs):
        time.sleep(0.05)
        if action == "create_note":
            return json.dumps(
                {
                    "title": "Per Action Note",
                    "content": "# Per Action Note",
                    "meta_data": {"tags": ["ai"], "summary": "ok"},
                }
            )
        if action == "create_flashcards":
            return ["Topic A", {"front": "Q1", "back": "A1"}]
        if action == "summarize":
            return "Created your note and flashcards."
        return "ok"

    monkeypatch.setattr(ai_routes, "ask_gemini", fake_ask_gemini)

    res = logged_in_client.post(
        "/ai-response",
        headers={
            "Accept": "application/x-ndjson",
            "X-AI-Request-Id": "req-ndjson-1",
        },
        json={"contents": [{"role": "user", "contents": "Make note and cards"}]},
    )
    assert res.status_code == 200
    assert "application/x-ndjson" in res.headers["content-type"]

    events = [json.loads(line) for line in res.text.strip().splitlines() if line.strip()]
    started = [e["action"] for e in events if e.get("type") == "action_start"]
    assert "intent_router" in started
    assert "create_note" in started
    assert "create_flashcards" in started
    assert events[-1]["type"] == "result"
    assert events[-1]["payload"]["flashcard_id"] is not None

    notes = db.scalars(select(Note).where(Note.user_id == user.id)).all()
    cards = db.scalars(select(Flashcard).where(Flashcard.user_id == user.id)).all()
    assert len(notes) == 1
    assert len(cards) == 1


def test_ai_response_timeout_does_not_save_note(
    logged_in_client, db, user, monkeypatch
):
    import json

    monkeypatch.setattr(
        ai_routes,
        "ask_intent_router",
        lambda *args, **kwargs: {"action": ["create_note"], "content": ["Slow Topic"]},
    )
    monkeypatch.setattr(
        ai_routes,
        "ask_gemini",
        lambda **kwargs: {"error": True, "type": "timeout", "msg": "timed out"},
    )

    res = logged_in_client.post(
        "/ai-response",
        headers={"Accept": "application/x-ndjson", "X-AI-Request-Id": "req-timeout-1"},
        json={"contents": [{"role": "user", "contents": "Create a note"}]},
    )
    assert res.status_code == 200
    events = [json.loads(line) for line in res.text.strip().splitlines() if line.strip()]
    err_evt = next(e for e in events if e.get("type") == "error")
    assert err_evt["status"] == 504
    assert err_evt["saved"] is False
    assert "Nothing was saved" in err_evt["message"]

    notes = db.scalars(select(Note).where(Note.user_id == user.id)).all()
    assert len(notes) == 0


def test_ai_cancel_is_user_scoped_and_prevents_commit(
    app, logged_in_client, db, user, other_user, monkeypatch
):
    import json
    from fastapi.testclient import TestClient
    from app.core.ai_cancel import register_request, unregister_request
    from tests.conftest import set_client_session

    # 1. Cross-user cancel attempt must NOT cancel primary user's request
    ev = register_request(user.id, "req-owned-by-user")
    try:
        with TestClient(app, follow_redirects=False) as other_client:
            set_client_session(other_client, {"user_id": other_user.id})
            cancel_res = other_client.post(
                "/ai/cancel", json={"request_id": "req-owned-by-user"}
            )
            assert cancel_res.status_code == 200
            assert ev.is_set() is False
    finally:
        unregister_request(user.id, "req-owned-by-user")

    # 2. Owner cancel during AI generation prevents DB commit
    def fake_create_note(*, action, **kwargs):
        logged_in_client.post("/ai/cancel", json={"request_id": "req-cancel-self"})
        return json.dumps(
            {
                "title": "Should Not Save",
                "content": "# Ghost",
                "meta_data": {},
            }
        )

    monkeypatch.setattr(
        ai_routes,
        "ask_intent_router",
        lambda *args, **kwargs: {"action": ["create_note"], "content": ["Ghost"]},
    )
    monkeypatch.setattr(ai_routes, "ask_gemini", fake_create_note)

    res = logged_in_client.post(
        "/ai-response",
        headers={"Accept": "application/x-ndjson", "X-AI-Request-Id": "req-cancel-self"},
        json={"contents": [{"role": "user", "contents": "Make ghost note"}]},
    )
    events = [json.loads(line) for line in res.text.strip().splitlines() if line.strip()]
    assert any(e.get("type") == "error" and e.get("saved") is False for e in events)
    assert len(db.scalars(select(Note).where(Note.user_id == user.id)).all()) == 0


def test_ai_response_partial_completion_keeps_first_and_skips_timed_out(
    logged_in_client, db, user, monkeypatch
):
    import json
    from app.models import Flashcard

    monkeypatch.setattr(ai_routes, "upsert_note_vector", lambda note: None)
    monkeypatch.setattr(
        ai_routes,
        "ask_intent_router",
        lambda *args, **kwargs: {
            "action": ["create_note", "create_flashcards"],
            "content": ["Saved Topic", "Timed Out Deck"],
        },
    )

    def fake_ask_gemini(*, action, **kwargs):
        if action == "create_note":
            return json.dumps(
                {
                    "title": "Saved First Note",
                    "content": "# Saved First Note",
                    "meta_data": {"tags": ["ok"], "summary": "ok"},
                }
            )
        return {"error": True, "type": "timeout", "msg": "timed out"}

    monkeypatch.setattr(ai_routes, "ask_gemini", fake_ask_gemini)

    res = logged_in_client.post(
        "/ai-response",
        headers={"Accept": "application/x-ndjson", "X-AI-Request-Id": "req-partial-1"},
        json={"contents": [{"role": "user", "contents": "Note and cards"}]},
    )
    events = [json.loads(line) for line in res.text.strip().splitlines() if line.strip()]
    err_evt = next(e for e in events if e.get("type") == "error")
    assert err_evt["status"] == 504
    assert err_evt["saved"] is False
    assert err_evt["completed_actions"] == ["create_note"]
    assert len(err_evt["created_ids"]["note_ids"]) == 1

    notes = db.scalars(select(Note).where(Note.user_id == user.id)).all()
    cards = db.scalars(select(Flashcard).where(Flashcard.user_id == user.id)).all()
    assert len(notes) == 1
    assert notes[0].title == "Saved First Note"
    assert len(cards) == 0
