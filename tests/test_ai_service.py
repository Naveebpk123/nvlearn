from ai_service import (
    is_ai_error,    
    ai_error,
    is_rate_limit_error,
    parse_json_object,
    validate_router_response,
)

def test_is_ai_error_returns_true_for_error_dict():
    assert is_ai_error({"error": True, "type": "api_error", "msg": "x"}) is True

def test_is_ai_error_returns_false_for_non_error_dict():
    assert is_ai_error({"error": False}) is False
    assert is_ai_error({"result": "something"}) is False

def test_is_ai_error_returns_false_for_non_dict():
    assert is_ai_error("string") is False
    assert is_ai_error([1, 2, 3]) is False
    assert is_ai_error(None) is False

def test_ai_error_builds_structured_dict():
    result = ai_error("rate_limit", "Too fast")
    assert result == {"error": True, "type": "rate_limit", "msg": "Too fast"}

def test_is_rate_limit_error_detects_429_in_message():
    assert is_rate_limit_error(Exception("429 Too Many Requests")) is True
    assert is_rate_limit_error(Exception("resource exhausted")) is True

def test_is_rate_limit_error_detects_status_code_attribute():
    class FakeErr(Exception):
        status_code = 429
    assert is_rate_limit_error(FakeErr("anything")) is True

def test_is_rate_limit_error_returns_false_for_other_errors():
    assert is_rate_limit_error(Exception("network timeout")) is False

def test_parse_json_object_accepts_valid_dict():
    assert parse_json_object('{"a": 1}', "fallback") == {"a": 1}

def test_parse_json_object_returns_error_for_invalid_json():
    result = parse_json_object("not json", "fallback msg")
    assert is_ai_error(result) is True
    assert result["msg"] == "fallback msg"

def test_parse_json_object_rejects_list_by_default():
    result = parse_json_object("[1, 2, 3]", "fallback")
    assert is_ai_error(result) is True

def test_parse_json_object_allows_list_when_requested():
    result = parse_json_object("[1, 2, 3]", "fallback", allow_list=True)
    assert result == [1, 2, 3]

def test_parse_json_object_passes_through_dict_unchanged():
    data = {"already": "parsed"}
    assert parse_json_object(data, "fallback") is data

def test_validate_router_response_returns_none_for_valid():
    response = {"action": ["chat"], "content": ["hello"]}
    assert validate_router_response(response) is None

def test_validate_router_response_rejects_mismatched_lengths():
    response = {"action": ["chat", "create_note"], "content": ["hello"]}
    result = validate_router_response(response)
    assert is_ai_error(result) is True

def test_validate_router_response_rejects_unknown_action():
    response = {"action": ["nonexistent_action"], "content": ["x"]}
    result = validate_router_response(response)
    assert is_ai_error(result) is True


def test_validate_router_response_accepts_rename_chat():
    response = {
        "action": ["chat", "rename_chat"],
        "content": ["<p>hi</p>", "Test Title"],
    }
    assert validate_router_response(response) is None


def test_build_ai_instructions_handles_rename_chat(monkeypatch):
    import ai_service
    monkeypatch.setattr(ai_service, "ask_intent_router", lambda *a, **kw: {
        "action": ["chat", "rename_chat"],
        "content": ["<p>hello</p>", "Hello Chat"],
    })
    instructions = ai_service.build_ai_instructions(
        contents=[{"role": "user", "contents": "hi"}],
        username="test",
        new_session=True,
    )
    actions = [i["action"] for i in instructions]
    assert "rename_chat" in actions
    rename_instruction = next(i for i in instructions if i["action"] == "rename_chat")
    assert rename_instruction["content"] == "Hello Chat"


def test_ask_gemini_raises_missing_api_key_without_user_keys(app):
    import pytest
    from types import SimpleNamespace
    import ai_service

    user = SimpleNamespace(
        note_ai_provider="gemini",
        note_gemini_key_encrypted=None,
        note_cf_account_id_encrypted=None,
        note_cf_api_token_encrypted=None,
        router_ai_provider="gemini",
        router_gemini_key_encrypted=None,
        router_cf_account_id_encrypted=None,
        router_cf_api_token_encrypted=None,
        default_practice_count=10,
    )
    with app.app_context():
        with pytest.raises(ai_service.MissingAPIKeyError):
            ai_service.ask_gemini("hello", "summarize", user=user)


def test_ask_gemini_detect_regions_requires_gemini_key(app):
    import pytest
    from types import SimpleNamespace
    import ai_service
    from app.settings.crypto import encrypt_secret

    with app.app_context():
        user_cf_only = SimpleNamespace(
            note_ai_provider="cloudflare",
            note_gemini_key_encrypted=None,
            note_cf_account_id_encrypted=encrypt_secret("acct1234"),
            note_cf_api_token_encrypted=encrypt_secret("tok1234"),
            router_ai_provider="cloudflare",
            router_gemini_key_encrypted=None,
            router_cf_account_id_encrypted=None,
            router_cf_api_token_encrypted=None,
            default_practice_count=10,
        )
        with pytest.raises(ai_service.MissingAPIKeyError) as exc_info:
            ai_service.ask_gemini(["img"], "detect_regions", user=user_cf_only)
        assert "Google Gemini" in str(exc_info.value)


def test_generate_meta_data_skips_notes_without_user_keys(app, db, user, monkeypatch):
    from app.models import Note
    from app.jobs import generate_meta_data

    note = Note(
        title="Test Note",
        md_content="Some content",
        html_content="<p>Some content</p>",
        in_bin=False,
        user_id=user.id,
        meta_data={"tags": ["error"], "is_invalid": True},
    )
    db.session.add(note)
    db.session.commit()

    called = False

    def fake_get_meta(*args, **kwargs):
        nonlocal called
        called = True
        return {}

    monkeypatch.setattr("app.jobs.get_meta_data", fake_get_meta)
    generate_meta_data(app)
    assert called is False


def test_user_has_role_configured_openai_compatible(app):
    from types import SimpleNamespace
    import ai_service

    incomplete = SimpleNamespace(
        note_ai_provider="openai_compatible",
        note_oai_base_url="http://localhost:11434/v1",
        note_ai_model="",
        note_oai_key_encrypted=None,
    )
    complete_local = SimpleNamespace(
        note_ai_provider="openai_compatible",
        note_oai_base_url="http://localhost:11434/v1",
        note_ai_model="llama3.2",
        note_oai_key_encrypted=None,
    )
    assert ai_service.user_has_role_configured(incomplete, "note") is False
    assert ai_service.user_has_role_configured(complete_local, "note") is True


def test_pinned_gemini_model_does_not_fallback_on_error(app, monkeypatch):
    from types import SimpleNamespace
    import ai_service
    from app.settings.crypto import encrypt_secret

    called_models = []

    class FakeModels:
        def generate_content(self, model, contents, config=None):
            called_models.append(model)
            raise RuntimeError("model unavailable")

        def list(self):
            return [
                SimpleNamespace(
                    name="models/gemini-2.5-pro",
                    supported_actions=["generateContent"],
                ),
                SimpleNamespace(
                    name="models/gemini-2.5-flash",
                    supported_actions=["generateContent"],
                ),
            ]

    class FakeClient:
        def __init__(self, api_key=None):
            self.models = FakeModels()

    monkeypatch.setattr(ai_service.genai, "Client", FakeClient)

    with app.app_context():
        pinned_user = SimpleNamespace(
            note_ai_provider="gemini",
            note_gemini_key_encrypted=encrypt_secret("AIza-pinned-test"),
            note_ai_model="gemini-2.5-flash",
            default_practice_count=10,
        )
        res = ai_service.ask_gemini("hello", "summarize", user=pinned_user)
        assert ai_service.is_ai_error(res)
        assert called_models == ["gemini-2.5-flash"]

        called_models.clear()
        auto_user = SimpleNamespace(
            note_ai_provider="gemini",
            note_gemini_key_encrypted=encrypt_secret("AIza-auto-test"),
            note_ai_model="auto",
            default_practice_count=10,
        )
        ai_service.ask_gemini("hello", "summarize", user=auto_user)
        assert len(called_models) == 2


def test_openai_compatible_router_and_actions(app, monkeypatch):
    import json
    from types import SimpleNamespace
    import ai_service

    posted_payloads = []

    class FakeResp:
        def __init__(self, status_code, payload):
            self.status_code = status_code
            self._payload = payload
            self.text = json.dumps(payload)

        def json(self):
            return self._payload

    def fake_post(url, headers=None, json=None, timeout=None):
        json_body = json or {}
        posted_payloads.append((url, headers, json_body, timeout))
        # Simulate HTTP 422 rejection whenever response_format is present for router calls
        if "response_format" in json_body and "Respond ONLY" in json_body["messages"][0].get("content", ""):
            return FakeResp(422, {"error": "response_format unsupported"})
        if "Respond ONLY" in json_body["messages"][0].get("content", ""):
            content = '{"action": ["chat"], "content": ["hello world"]}'
        elif "flashcard" in json_body["messages"][0].get("content", "").lower():
            content = '[{"question": "Q1", "answer": "A1"}]'
        else:
            content = '{"title": "Test Title", "tags": ["test"], "content": "Note body"}'
        return FakeResp(
            200,
            {"choices": [{"message": {"content": content}}]},
        )

    monkeypatch.setattr(ai_service.requests, "post", fake_post)

    user = SimpleNamespace(
        router_ai_provider="openai_compatible",
        router_oai_base_url="http://localhost:11434/v1/",
        router_ai_model="llama3.2",
        router_oai_key_encrypted=None,
        note_ai_provider="openai_compatible",
        note_oai_base_url="http://localhost:11434/v1",
        note_ai_model="qwen2.5:14b",
        note_oai_key_encrypted=None,
        default_practice_count=5,
        custom_ai_instructions="",
    )

    with app.app_context():
        router_res = ai_service.ask_intent_router(
            [{"role": "user", "contents": "hi"}],
            username="alice",
            chat_only=True,
            user=user,
        )
        assert router_res == {"action": ["chat"], "content": ["hello world"]}
        assert posted_payloads[0][0] == "http://localhost:11434/v1/chat/completions"
        assert posted_payloads[0][2]["response_format"]["type"] == "json_schema"
        assert posted_payloads[0][2]["response_format"]["json_schema"]["name"] == "nvlearn_response"
        assert posted_payloads[1][2]["response_format"] == {"type": "json_object"}
        assert "response_format" not in posted_payloads[2][2]
        assert posted_payloads[0][3] == (10, 180)

        posted_payloads.clear()
        note_res = ai_service.ask_gemini("make note", "create_note", user=user)
        assert json.loads(note_res)["title"] == "Test Title"
        assert posted_payloads[0][2]["model"] == "qwen2.5:14b"

        cards_res = ai_service.ask_gemini("make flashcards", "create_flashcards", count=1, user=user)
        assert cards_res == [{"question": "Q1", "answer": "A1"}]

        html_out, md_out = ai_service.ask_gemini("summarize this", "note_action", user=user)
        assert isinstance(html_out, str) and isinstance(md_out, str) and len(md_out) > 0


def test_user_ai_timeout_clamping_and_read_timeout_error(app, monkeypatch):
    from types import SimpleNamespace
    import requests as req_lib
    import ai_service

    with app.app_context():
        assert ai_service._get_user_ai_timeout(SimpleNamespace(ai_request_timeout=None)) == 180
        assert ai_service._get_user_ai_timeout(SimpleNamespace(ai_request_timeout=5)) == 15
        assert ai_service._get_user_ai_timeout(SimpleNamespace(ai_request_timeout=999)) == 600
        assert ai_service._get_user_ai_timeout(SimpleNamespace(ai_request_timeout=240)) == 240

        seen_timeouts = []

        def fake_post_timeout(url, headers=None, json=None, timeout=None):
            seen_timeouts.append(timeout)
            raise req_lib.exceptions.ReadTimeout("timed out reading response")

        monkeypatch.setattr(ai_service.requests, "post", fake_post_timeout)

        timeout_user = SimpleNamespace(
            router_ai_provider="openai_compatible",
            router_oai_base_url="http://localhost:11434/v1",
            router_ai_model="llama3.2",
            router_oai_key_encrypted=None,
            note_ai_provider="openai_compatible",
            note_oai_base_url="http://localhost:11434/v1",
            note_ai_model="llama3.2",
            note_oai_key_encrypted=None,
            ai_request_timeout=240,
            default_practice_count=10,
            custom_ai_instructions="",
        )

        router_res = ai_service.ask_intent_router(
            [{"role": "user", "contents": "hi"}],
            chat_only=True,
            user=timeout_user,
        )
        assert router_res["error"] is True
        assert router_res["type"] == "timeout"
        assert "Settings" in router_res["msg"]
        assert "240s" in router_res["msg"]

        note_res = ai_service.ask_gemini("hello", "summarize", user=timeout_user)
        assert note_res["error"] is True
        assert note_res["type"] == "timeout"
        assert "Settings" in note_res["msg"]
        assert seen_timeouts == [(10, 240), (10, 240)]
