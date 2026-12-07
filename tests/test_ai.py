from app.ai import routes as ai_routes
from app.models import Note


# ── Auth guard ────────────────────────────────────────────────────────────────


def test_ai_chat_requires_login(client):
    response = client.get("/ai-chat")
    assert response.status_code == 302
    assert "/login" in response.headers["Location"]


def test_ai_chat_loads_for_logged_in_user(logged_in_client):
    response = logged_in_client.get("/ai-chat")
    assert response.status_code == 200
    assert b"Test User" in response.data


def test_ai_response_requires_login(client):
    response = client.post("/ai-response", json={"contents": []})
    assert response.status_code == 302
    assert "/login" in response.headers["Location"]


# ── Chat action ───────────────────────────────────────────────────────────────


def test_ai_response_chat_returns_html(logged_in_client, monkeypatch):
    monkeypatch.setattr(
        ai_routes,
        "build_ai_instructions",
        lambda **kwargs: [{"action": "chat", "content": "<p>Hello</p>"}],
    )
    response = logged_in_client.post("/ai-response", json={"contents": []})
    assert response.status_code == 200
    data = response.get_json()
    assert data["chat"] == "<p>Hello</p>"
    assert data["flashcard_id"] is None
    assert data["quiz_id"] is None


def test_ai_response_chat_does_not_create_note(logged_in_client, db, user, monkeypatch):
    monkeypatch.setattr(
        ai_routes,
        "build_ai_instructions",
        lambda **kwargs: [{"action": "chat", "content": "<p>Hello</p>"}],
    )
    response = logged_in_client.post("/ai-response", json={"contents": []})
    assert response.status_code == 200
    notes = db.session.scalars(db.select(Note).where(Note.user_id == user.id)).all()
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
    note = db.session.scalars(
        db.select(Note).where(Note.user_id == user.id, Note.title == "AI Study Note")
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
    data = response.get_json()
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
    data = response.get_json()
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
    with logged_in_client.session_transaction() as sess:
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
    db.session.add(note)
    db.session.commit()

    monkeypatch.setattr(
        ai_routes,
        "build_ai_instructions",
        lambda **kwargs: [{"action": "note_action", "content": "summarize"}],
    )
    monkeypatch.setattr(
        ai_routes, "get_notes_for_action", lambda *args, **kwargs: ([note], None, False)
    )
    monkeypatch.setattr(
        ai_routes, "chunk_notes_content", lambda notes, user_id=None: ["Some content"]
    )
    monkeypatch.setattr(
        ai_routes,
        "ask_gemini",
        lambda **kwargs: {"error": True, "type": "api_error", "msg": "gemini failed"},
    )

    response = logged_in_client.post("/ai-response", json={"contents": []})
    assert response.status_code == 200
    data = response.get_json()
    assert "gemini failed" in data["chat"]


# ── BYOK & Missing API Key Handling ───────────────────────────────────────────


def test_ai_chat_shows_warning_banner_when_no_api_key(logged_in_client):
    resp = logged_in_client.get("/ai-chat")
    assert resp.status_code == 200
    assert b"No AI API key configured" in resp.data
    assert b"Note &amp; Study Engine" in resp.data
    assert b"Intent Router" in resp.data
    assert b"/settings/#ai" in resp.data
    assert b'id="user-input"' in resp.data
    assert b"disabled" in resp.data


def test_ai_chat_hides_warning_banner_when_user_has_gemini_key(
    logged_in_client, db, user
):
    from app.settings.crypto import encrypt_secret

    user.note_ai_provider = "gemini"
    user.note_gemini_key_encrypted = encrypt_secret("AIza-fake-key-1234")
    user.router_ai_provider = "gemini"
    user.router_gemini_key_encrypted = encrypt_secret("AIza-fake-router-1234")
    db.session.commit()

    resp = logged_in_client.get("/ai-chat")
    assert resp.status_code == 200
    assert b"No AI API key configured" not in resp.data


def test_ai_response_returns_400_json_when_missing_api_key(logged_in_client):
    resp = logged_in_client.post(
        "/ai-response",
        json={"contents": [{"role": "user", "contents": "Hello"}]},
    )
    assert resp.status_code == 400
    data = resp.get_json()
    assert data["status"] == "error"
    assert data["redirect"] == "/settings#ai"


def test_settings_openai_compatible_fetch_save_test_remove(
    logged_in_client, db, user, monkeypatch
):
    from types import SimpleNamespace
    import requests as req_lib

    page_resp = logged_in_client.get("/settings/")
    assert page_resp.status_code == 200
    assert b"OpenAI-Compatible" in page_resp.data
    assert b"noteOaiBaseUrlInput" in page_resp.data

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
    fetch_data = fetch_resp.get_json()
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
    save_data = save_resp.get_json()
    assert save_data["status"] == "success"
    assert save_data["model"] == "llama3.2"

    db.session.refresh(user)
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
    assert test_resp.get_json()["status"] == "success"

    remove_resp = logged_in_client.post(
        "/settings/remove-ai-role",
        json={"role": "note"},
    )
    assert remove_resp.status_code == 200
    db.session.refresh(user)
    assert user.note_oai_base_url is None
    assert user.note_ai_model is None
    assert user.note_oai_key_encrypted is None


def test_settings_ai_response_timeout_save_and_validation(logged_in_client, db, user):
    page_resp = logged_in_client.get("/settings/")
    assert page_resp.status_code == 200
    assert b'id="ai-request-timeout"' in page_resp.data
    assert b'id="ai-context-window"' in page_resp.data
    assert b"window.NVLEARN_AI_TIMEOUT_SECONDS" in page_resp.data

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
    payload = ok_resp.get_json()
    assert payload["ai_request_timeout"] == 300
    assert payload["ai_context_window"] == 16384
    db.session.refresh(user)
    assert user.ai_request_timeout == 300
    assert user.ai_context_window == 16384

    chat_resp = logged_in_client.get("/ai-chat")
    assert chat_resp.status_code == 200
    assert b"window.NVLEARN_AI_TIMEOUT_SECONDS = 300;" in chat_resp.data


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
    data = resp.get_json()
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
    fetch_data = fetch_resp.get_json()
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
    gem_msg = gem_resp.get_json()["message"]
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
    cf_msg = cf_resp.get_json()["message"]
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
    oai_msg = oai_resp.get_json()["message"]
    assert "ImportError" not in oai_msg
    assert "C:\\Users" not in oai_msg
    assert "Connection test failed" in oai_msg

    not_found_api = logged_in_client.get("/api/nonexistent-endpoint")
    assert not_found_api.status_code == 404
    assert not_found_api.get_json()["error"] is True
