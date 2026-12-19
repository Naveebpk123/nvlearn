"""
AI integrations — strict Bring-Your-Own-Key (BYOK) routing across Google
Gemini and Cloudflare Workers AI for the Note & Study Engine and Intent Router.

Supports per-user encrypted API credentials, dynamic Gemini model discovery via
`client.models.list()`, and thread-safe per-key rate-limit blacklisting.
"""

from datetime import datetime, timedelta
import hashlib
import json
import logging
import re
import threading
import time
from zoneinfo import ZoneInfo

import requests
from google import genai
from google.genai import types

from app.core.context import app_config_var, current_user_var
from app.settings.crypto import decrypt_secret
from prompts import *
from utils import md_to_html

logger = logging.getLogger(__name__)

_DISCOVERY_LOCK = threading.Lock()
_DISCOVERED_MODELS_CACHE: dict[str, tuple[float, list[str]]] = {}
_MODEL_COOLDOWNS: dict[tuple[str, str], float] = {}
_DISCOVERY_TTL_SECONDS = 21600
_EXCLUDED_MODEL_TAGS = (
    "tts",
    "image",
    "nano-banana",
    "omni",
    "live",
    "transcribe",
    "embedding",
    "aqa",
    "robotics",
    "computer-use",
    "deep-research",
)
_GEMINI_4_TIERS = ("hydrogen", "neon", "carbon", "argon")
_FALLBACK_DISCOVERY_MODELS = ["gemini-3.8-flash", "gemini-3.5-flash-lite"]


class MissingAPIKeyError(Exception):
    """Raised when no personal AI API key is configured for the requested operation."""

    def __init__(
        self,
        message="No personal AI API key configured. Please add your Gemini or Cloudflare key in Settings.",
    ):
        super().__init__(message)


class AITimeoutError(Exception):
    """Raised when an individual AI call exceeds the configured response timeout."""


class AICancelledError(Exception):
    """Raised when an in-flight AI request is cancelled or the client disconnects."""


def _is_timeout_error(err: object) -> bool:
    """Return True if err represents a network/SDK timeout (requests, httpx, or stdlib)."""
    if isinstance(err, (requests.exceptions.Timeout, TimeoutError)):
        return True
    name = type(err).__name__.lower()
    return "timeout" in name


# ── Error + validation helpers ────────────────────────────────────────

def is_rate_limit_error(e):
    """Check if an exception is a 429 / rate-limit error."""
    error_str = str(e).lower()
    if (
        "429" in error_str
        or "rate limit" in error_str
        or "too many requests" in error_str
        or "resource exhausted" in error_str
    ):
        return True
    if hasattr(e, "status_code") and e.status_code == 429:
        return True
    if hasattr(e, "code") and e.code == 429:
        return True
    return False


def is_ai_error(response):
    """Check if an AI function returned a structured error dict."""
    return isinstance(response, dict) and response.get("error") is True


def ai_error(error_type, msg):
    """Build a structured AI error dict."""
    return {"error": True, "type": error_type, "msg": msg}


def parse_json_object(raw, msg, allow_list=False):
    if isinstance(raw, (dict, list)):
        return raw
    if not isinstance(raw, str) or not raw.strip():
        return ai_error("invalid_json", msg)
    try:
        decoder = json.JSONDecoder()
        parsed, _ = decoder.raw_decode(raw.strip())
    except json.JSONDecodeError as e:
        logger.error(
            "[parse_json_object] JSON decode error: %s | raw=%s", e, raw[:200]
        )
        return ai_error("invalid_json", msg)
    valid_types = (dict, list) if allow_list else dict
    if not isinstance(parsed, valid_types):
        return ai_error("invalid_json", msg)
    return parsed


def validate_router_response(response_json):
    """Validate the shape of a Cloudflare intent-router response."""
    if not isinstance(response_json, dict):
        return ai_error(
            "invalid_json",
            "NVLearn AI is currently experiencing some errors. Please try again.",
        )
    actions = response_json.get("action")
    contents = response_json.get("content")
    if not isinstance(actions, list) or not isinstance(contents, list):
        return ai_error(
            "invalid_json",
            "NVLearn AI is currently experiencing some errors. Please try again.",
        )
    if len(actions) != len(contents):
        return ai_error(
            "invalid_json",
            "NVLearn AI returned is currently experiencing some errors. Please try again.",
        )
    for i in range(len(actions)):
        if actions[i] == "create_flashcard":
            actions[i] = "create_flashcards"
    valid_actions = {
        "chat",
        "create_note",
        "get_note",
        "note_action",
        "create_flashcards",
        "create_quiz",
        "rename_chat"
    }
    if any(action not in valid_actions for action in actions):
        invalid = [a for a in actions if a not in valid_actions]
        logger.warning(
            "[validate_router_response] Invalid actions found: %s", invalid
        )
        return ai_error(
            "invalid_action",
            "NVLearn AI is currently experiencing some errors. Please try again.",
        )
    return None


# ── Intent router (Cloudflare Workers AI) ────────────────────────────

def ask_intent_router(contents, username="", chat_only=False, new_session=False, custom_instructions=None, user=None):
    """Route chat history through Cloudflare Workers AI and return parsed intent JSON or an error dict."""
    if chat_only:
        system_prompt = CHAT_ONLY_PROMPT
    elif new_session:
        system_prompt = SYSTEM_PROMPT_WITH_RENAME
    else:
        system_prompt = SYSTEM_PROMPT

    system_content = (
        system_prompt
        + f"\nusername of user is: {username}\nRespond ONLY in valid JSON format matching the schema."
    )
    if custom_instructions and str(custom_instructions).strip():
        system_content += f"\n\nUser study preferences:\n{str(custom_instructions).strip()}"

    messages = [
        {
            "role": "system",
            "content": system_content,
        }
    ]

    for msg in contents:
        role = msg.get("role")
        msg_content = msg.get("contents")
        if role == "user":
            messages.append({"role": "user", "content": msg_content})
        elif role == "assistant":
            messages.append({"role": "assistant", "content": msg_content})

    provider = _get_role_provider(_resolve_user(user), "router")
    timeout = _get_user_ai_timeout(user)
    if provider == "openai_compatible":
        base_url, oai_key = _get_role_openai_credentials(user, "router")
        model = _get_role_model(user, "router")
        if not (base_url and model):
            raise MissingAPIKeyError(
                "Intent Router API key is not configured. Please configure it in Settings → AI & API Key."
            )
        router_json_schema = {
            "type": "object",
            "properties": {
                "action": {"type": "array", "items": {"type": "string"}},
                "content": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["action", "content"],
            "additionalProperties": False,
        }
        try:
            raw_content = _ask_openai_compatible(
                messages,
                base_url,
                oai_key,
                model,
                response_schema=router_json_schema,
                max_tokens=4096,
                timeout=timeout,
            )
            if not raw_content:
                return ai_error(
                    "api_error",
                    "NVLearn AI is currently experiencing some issues. Please try again shortly.",
                )
            response_json = parse_json_object(
                raw_content,
                "NVLearn AI is currently experiencing some errors. Please try again.",
            )
            if is_ai_error(response_json):
                return response_json
            validation_error = validate_router_response(response_json)
            if validation_error:
                return validation_error
            return response_json
        except requests.exceptions.Timeout:
            logger.warning("[ask_intent_router] OpenAI-compatible router timed out after %ss.", timeout)
            return ai_error("timeout", _timeout_error_message(timeout))
        except Exception as e:
            if is_rate_limit_error(e):
                return ai_error(
                    "rate_limit",
                    "NVLearn AI is receiving too many requests right now. Please wait a few minutes before trying again.",
                )
            logger.exception("[ask_intent_router] OpenAI-compatible router error: %s", e)
            return ai_error(
                "api_error",
                "NVLearn AI is currently experiencing some issues. Please try again shortly.",
            )

    if provider == "gemini":
        client, key_fp = _get_role_gemini_session(user, "router")
        if client is None:
            raise MissingAPIKeyError(
                "Intent Router API key is not configured. Please configure it in Settings → AI & API Key."
            )

        router_contents = [
            types.Content(
                role="model" if m["role"] == "assistant" else "user",
                parts=[types.Part.from_text(text=str(m["content"] or ""))],
            )
            for m in messages[1:]
        ]
        router_schema = types.Schema(
            type=types.Type.OBJECT,
            properties={
                "action": types.Schema(
                    type=types.Type.ARRAY,
                    items=types.Schema(type=types.Type.STRING),
                ),
                "content": types.Schema(
                    type=types.Type.ARRAY,
                    items=types.Schema(type=types.Type.STRING),
                ),
            },
            required=["action", "content"],
        )
        last_err = None
        last_validation_err = None
        selected_model = _get_role_model(user, "router")
        router_models = (
            _get_ordered_gemini_models(client, key_fp, prefer_lite=True)
            if selected_model == "auto"
            else [selected_model]
        )
        for model in router_models:
            try:
                res = client.models.generate_content(
                    model=model,
                    contents=router_contents,
                    config=types.GenerateContentConfig(
                        system_instruction=system_content,
                        response_mime_type="application/json",
                        response_schema=router_schema,
                    ),
                )
                response_json = parse_json_object(
                    res.text,
                    "NVLearn AI is currently experiencing some errors. Please try again.",
                )
                if is_ai_error(response_json):
                    last_validation_err = response_json
                    logger.warning(
                        "[ask_intent_router] Gemini router '%s' failed schema/action validation; trying next model.",
                        model,
                    )
                    continue
                validation_error = validate_router_response(response_json)
                if validation_error:
                    last_validation_err = validation_error
                    logger.warning(
                        "[ask_intent_router] Gemini router '%s' failed schema/action validation; trying next model.",
                        model,
                    )
                    continue
                return response_json
            except Exception as e:
                last_err = e
                logger.warning("[ask_intent_router] Gemini router '%s' failed: %s", model, e)
                if _is_timeout_error(e):
                    return ai_error("timeout", _timeout_error_message(timeout))
                if selected_model == "auto" and is_rate_limit_error(e):
                    _record_gemini_rate_limit(key_fp, model, e)
                continue
        if last_err and _is_timeout_error(last_err):
            return ai_error("timeout", _timeout_error_message(timeout))
        if last_err and is_rate_limit_error(last_err):
            return ai_error(
                "rate_limit",
                "NVLearn AI is receiving too many requests right now. Please wait a few minutes before trying again.",
            )
        if last_validation_err:
            return last_validation_err
        return ai_error(
            "api_error",
            "NVLearn AI is currently experiencing some issues. Please try again shortly.",
        )

    cf_account_id, cf_api_token = _get_role_cloudflare_credentials(user, "router")
    if not (cf_account_id and cf_api_token):
        raise MissingAPIKeyError(
            "Intent Router API key is not configured. Please configure it in Settings → AI & API Key."
        )

    cf_router_model = _get_role_model(user, "router")
    url = (
        f"https://api.cloudflare.com/client/v4/accounts/"
        f"{cf_account_id}/ai/run/{cf_router_model}"
    )
    headers = {
        "Authorization": f"Bearer {cf_api_token}",
        "Content-Type": "application/json",
    }
    payload = {
        "messages": messages,
        "max_tokens": 4096,
        "response_format": {
            "type": "json_schema",
            "json_schema": {
                "type": "object",
                "properties": {
                    "action": {"type": "array", "items": {"type": "string"}},
                    "content": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["action", "content"],
            },
        },
    }

    try:
        response = requests.post(url, headers=headers, json=payload, timeout=(10, timeout))

        if response.status_code == 429:
            return ai_error(
                "rate_limit",
                "NVLearn AI is receiving too many requests right now. Please wait a few minutes before trying again.",
            )

        res_data = response.json()
        if not res_data.get("success", False):
            logger.error(
                "[ask_intent_router] Intent router returned error: %s", res_data
            )
            return ai_error(
                "api_error",
                "NVLearn AI is currently experiencing some issues. Please try again shortly.",
            )

        raw_content = res_data.get("result", {}).get("response", "")

        response_json = parse_json_object(
            raw_content,
            "NVLearn AI is currently experiencing some errors. Please try again.",
        )

        if is_ai_error(response_json):
            return response_json

        validation_error = validate_router_response(response_json)
        if validation_error:
            return validation_error
        prompt_used = None
        if system_prompt == SYSTEM_PROMPT:
            prompt_used = 'wrong'
        print(response_json, prompt_used)
        return response_json

    except requests.exceptions.Timeout:
        logger.warning("[ask_intent_router] Cloudflare router timed out after %ss.", timeout)
        return ai_error("timeout", _timeout_error_message(timeout))
    except Exception as e:
        if is_rate_limit_error(e):
            logger.warning("[ask_intent_router] Rate limit hit: %s", e)
            return ai_error(
                "rate_limit",
                "NVLearn AI is receiving too many requests right now. Please wait a few minutes before trying again.",
            )
        logger.exception("[ask_intent_router] API error: %s", e)
        return ai_error(
            "api_error",
            "NVLearn AI is currently experiencing some issues. Please try again shortly.",
        )


# ── Instruction builder ──────────────────────────────────────────────

def _sanitize_metadata_content(text):
    """Strip embedded base64 images/Mermaid blocks, collapse whitespace, and cap at 10,000 chars."""
    if not isinstance(text, str):
        return str(text or "")
    sanitized = re.sub(r"data:image/[^;]+;base64,[A-Za-z0-9+/=]+", "[image]", text)
    sanitized = re.sub(r"\[\[MERMAID_START\]\][\s\S]*?\[\[MERMAID_END\]\]", "[diagram]", sanitized)
    sanitized = re.sub(r"\s+", " ", sanitized).strip()
    return sanitized[:10000]


def build_ai_instructions(contents, username, metadata=False, chat_only=False, new_session=False, custom_instructions=None, user=None):
    """Convert raw user input or router output into a list of executable action dicts."""
    instructions = []

    if metadata:
        try:
            sanitized_contents = _sanitize_metadata_content(contents)
            result = ask_gemini(
                f"Return the metadata of this note:\n{sanitized_contents}",
                action="metadata",
                user=user,
            )
            if is_ai_error(result):
                return "error"
            json_metadata = parse_json_object(
                result, "Metadata generation returned invalid JSON."
            )
            if is_ai_error(json_metadata) or not isinstance(
                json_metadata.get("meta_data"), dict
            ):
                return "error"
            return json_metadata["meta_data"]
        except MissingAPIKeyError:
            raise
        except Exception as e:
            logger.exception(
                "[build_ai_instructions] Metadata generation failed: %s", e
            )
            return "error"

    response_json = ask_intent_router(
        contents,
        username,
        chat_only=chat_only,
        new_session=new_session,
        custom_instructions=custom_instructions,
        user=user,
    )
    if is_ai_error(response_json):
        return [{"action": "error", "content": response_json}]

    actions = response_json["action"]
    for i, action in enumerate(actions):
        if action == "chat":
            reply = response_json["content"][i]
            html_output = md_to_html(reply)
            instructions.append({"action": "chat", "content": html_output})
        elif action == "create_note":
            instruction = response_json["content"][i]
            gemini_response = ask_gemini(
                question=f"Create note on:{instruction}",
                action="create_note",
                user=user,
                role="note",
            )
            if is_ai_error(gemini_response):
                instructions.append(
                    {"action": "error", "content": gemini_response}
                )
                continue
            json_gemini_response = parse_json_object(
                gemini_response, "Note creation failed. Please try again."
            )
            if is_ai_error(json_gemini_response):
                instructions.append(
                    {"action": "error", "content": json_gemini_response}
                )
                continue
            required_fields = {"title", "content", "meta_data"}
            if not required_fields.issubset(
                json_gemini_response
            ) or not isinstance(json_gemini_response.get("meta_data"), dict):
                instructions.append(
                    {
                        "action": "error",
                        "content": ai_error(
                            "invalid_json",
                            "Note creation failed. Please try again.",
                        ),
                    }
                )
                continue
            json_gemini_response["html_content"] = md_to_html(
                json_gemini_response["content"]
            )
            instructions.append(
                {"action": "create_note", "content": json_gemini_response}
            )
        elif action == "get_note":
            instructions.append(
                {"action": "get_note", "content": response_json["content"][i]}
            )
        elif action == "note_action":
            instructions.append(
                {"action": "note_action", "content": response_json["content"][i]}
            )
        elif action == "create_flashcards":
            instructions.append(
                {
                    "action": "create_flashcards",
                    "content": response_json["content"][i],
                }
            )
        elif action == "create_quiz":
            instructions.append(
                {"action": "create_quiz", "content": response_json["content"][i]}
            )
        elif action == "rename_chat":
            instructions.append(
                {"action": "rename_chat", "content": response_json["content"][i]}
            )
    return instructions


# ── Per-user provider & credential helpers ───────────────────────────

def _resolve_user(user=None):
    """Return the explicitly provided user, or active request/background user."""
    if user is not None:
        return user
    return current_user_var.get()


def _get_role_provider(user=None, role="note"):
    """Return the selected provider ('gemini', 'cloudflare', or 'openai_compatible') for the given role."""
    resolved = _resolve_user(user)
    if role == "router":
        provider = getattr(resolved, "router_ai_provider", None) if resolved else None
    else:
        provider = getattr(resolved, "note_ai_provider", None) if resolved else None
    return provider if provider in {"gemini", "cloudflare", "openai_compatible"} else "gemini"


def _get_role_openai_credentials(user=None, role="note"):
    """Return (base_url, api_key) for an OpenAI-compatible role configuration."""
    resolved = _resolve_user(user)
    if not resolved:
        return "", ""
    url_attr = "router_oai_base_url" if role == "router" else "note_oai_base_url"
    key_attr = "router_oai_key_encrypted" if role == "router" else "note_oai_key_encrypted"
    base_url = (getattr(resolved, url_attr, None) or "").strip().rstrip("/")
    api_key = ""
    encrypted = getattr(resolved, key_attr, None)
    if encrypted:
        try:
            api_key = decrypt_secret(encrypted) or ""
        except Exception as e:
            logger.warning("[ai_service] Failed to decrypt %s OpenAI-compatible key: %s", role, e)
    return base_url, api_key


def _get_role_model(user=None, role="note") -> str:
    """Return the configured model for the given role, or provider-specific default."""
    resolved = _resolve_user(user)
    attr = "router_ai_model" if role == "router" else "note_ai_model"
    raw = (getattr(resolved, attr, None) or "").strip() if resolved else ""
    if raw:
        return raw
    provider = _get_role_provider(resolved, role)
    if provider == "gemini":
        return "auto"
    if provider == "cloudflare":
        return (
            "@cf/meta/llama-3.3-70b-instruct-fp8-fast"
            if role == "router"
            else "@cf/zai-org/glm-4.7-flash"
        )
    return ""


def _get_user_ai_timeout(user=None) -> int:
    """Return the clamped AI request timeout (15..600s) from user override or app config."""
    resolved = _resolve_user(user)
    raw = getattr(resolved, "ai_request_timeout", None) if resolved is not None else None
    if raw is None:
        cfg = app_config_var.get()
        raw = getattr(cfg, "AI_REQUEST_TIMEOUT", 180)
    try:
        val = int(raw)
    except (TypeError, ValueError):
        val = 180
    return max(15, min(600, val))


def _timeout_error_message(timeout: int) -> str:
    """Build a clear user-facing timeout message."""
    return (
        f"The AI model took longer than {timeout}s to respond. "
        "If using a local model (such as Ollama), it may still be loading into memory—"
        "try again or increase AI Response Timeout in Settings."
    )


def _key_fingerprint(api_key: str) -> str:
    """Return a short non-reversible SHA-256 fingerprint for per-key caching."""
    if not api_key:
        return ""
    return hashlib.sha256(api_key.encode("utf-8")).hexdigest()[:16]


def _get_role_gemini_session(user=None, role="note"):
    """Return (genai.Client, key_fp) for the given role, or (None, None) if unconfigured."""
    resolved = _resolve_user(user)
    attr = "router_gemini_key_encrypted" if role == "router" else "note_gemini_key_encrypted"
    encrypted = getattr(resolved, attr, None) if resolved else None
    if encrypted:
        try:
            personal_key = decrypt_secret(encrypted)
            if personal_key:
                key_fp = _key_fingerprint(personal_key)
                timeout_ms = _get_user_ai_timeout(resolved) * 1000
                try:
                    client = genai.Client(
                        api_key=personal_key,
                        http_options=types.HttpOptions(timeout=timeout_ms),
                    )
                except (TypeError, AttributeError):
                    client = genai.Client(api_key=personal_key)
                return client, key_fp
        except Exception as e:
            logger.warning("[ai_service] Failed to decrypt %s Gemini key: %s", role, e)
    return None, None


def _seconds_until_midnight_pt() -> float:
    """Compute seconds remaining until next 00:00 Pacific Time (RPD reset)."""
    try:
        tz = ZoneInfo("America/Los_Angeles")
        now_pt = datetime.now(tz)
        next_midnight = (now_pt + timedelta(days=1)).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        return max(1.0, (next_midnight - now_pt).total_seconds())
    except Exception:
        return 86400.0


def _record_gemini_rate_limit(key_fp: str, model_id: str, err: Exception) -> None:
    """Record a per-key rate-limit cooldown for a Gemini model (daily/zero vs per-minute)."""
    if not key_fp:
        return
    err_str = str(err).lower()
    if (
        "perday" in err_str
        or "requestsperday" in err_str
        or "limit: 0" in err_str
        or "limit:0" in err_str
    ):
        cooldown_seconds = _seconds_until_midnight_pt()
        reason = "daily/zero-quota"
    else:
        cooldown_seconds = 65.0
        reason = "per-minute"

    with _DISCOVERY_LOCK:
        _MODEL_COOLDOWNS[(key_fp, model_id)] = time.time() + cooldown_seconds
    logger.warning(
        "[gemini_rate_limit] Blacklisted model '%s' (key=%s) for %.0fs (%s).",
        model_id,
        key_fp,
        cooldown_seconds,
        reason,
    )


def _discover_gemini_models(client, key_fp: str) -> list[str]:
    """Discover supported text-capable Gemini models for this API key, cached for 6 hours."""
    now = time.time()
    if key_fp:
        with _DISCOVERY_LOCK:
            cached = _DISCOVERED_MODELS_CACHE.get(key_fp)
            if cached and now < cached[0]:
                return list(cached[1])

    try:
        discovered: list[str] = []
        seen: set[str] = set()
        for m in client.models.list():
            actions = getattr(m, "supported_actions", None) or []
            if "generateContent" not in actions:
                continue
            name = getattr(m, "name", "") or ""
            model_id = name.removeprefix("models/")
            if not model_id.startswith("gemini-"):
                continue
            lower_id = model_id.lower()
            if any(tag in lower_id for tag in _EXCLUDED_MODEL_TAGS):
                continue
            if model_id not in seen:
                seen.add(model_id)
                discovered.append(model_id)

        if discovered:
            if key_fp:
                with _DISCOVERY_LOCK:
                    _DISCOVERED_MODELS_CACHE[key_fp] = (
                        time.time() + _DISCOVERY_TTL_SECONDS,
                        discovered,
                    )
            return list(discovered)
    except Exception as e:
        logger.warning("[_discover_gemini_models] Model discovery failed: %s", e)

    return list(_FALLBACK_DISCOVERY_MODELS)


def _get_ordered_gemini_models(client, key_fp: str, prefer_lite: bool = False) -> list[str]:
    """Return discovered Gemini models sorted by tier/version, skipping cooled-down models."""
    models = _discover_gemini_models(client, key_fp)

    def sort_key(model_id: str):
        lower_id = model_id.lower()
        ver_match = re.search(r"gemini-(\d+(?:\.\d+)?)", lower_id)
        version = float(ver_match.group(1)) if ver_match else 0.0
        is_preview = 1 if ("preview" in lower_id or "exp" in lower_id) else 0
        if prefer_lite:
            if "lite" in lower_id:
                tier_rank = 0
            elif "flash" in lower_id:
                tier_rank = 1
            else:
                tier_rank = 2
        else:
            if any(tag in lower_id for tag in _GEMINI_4_TIERS) or (
                "flash" in lower_id and "lite" not in lower_id
            ):
                tier_rank = 0
            elif "pro" in lower_id:
                tier_rank = 1
            elif "lite" in lower_id:
                tier_rank = 2
            else:
                tier_rank = 3
        return (tier_rank, -version, is_preview, model_id)

    sorted_models = sorted(models, key=sort_key)
    if not key_fp:
        return sorted_models

    now = time.time()
    with _DISCOVERY_LOCK:
        available = [
            m for m in sorted_models
            if now >= _MODEL_COOLDOWNS.get((key_fp, m), 0.0)
        ]
    return available if available else sorted_models


def _get_role_cloudflare_credentials(user=None, role="note"):
    """Return (account_id, api_token) for the given role, or (None, None)."""
    resolved = _resolve_user(user)
    if not resolved:
        return None, None
    acct_attr = "router_cf_account_id_encrypted" if role == "router" else "note_cf_account_id_encrypted"
    tok_attr = "router_cf_api_token_encrypted" if role == "router" else "note_cf_api_token_encrypted"
    acct_enc = getattr(resolved, acct_attr, None)
    tok_enc = getattr(resolved, tok_attr, None)
    if acct_enc and tok_enc:
        try:
            acct_id = decrypt_secret(acct_enc)
            api_tok = decrypt_secret(tok_enc)
            if acct_id and api_tok:
                return acct_id, api_tok
        except Exception as e:
            logger.warning("[ai_service] Failed to decrypt %s Cloudflare credentials: %s", role, e)
    return None, None


_CF_PRESET_MODELS = [
    "@cf/meta/llama-3.3-70b-instruct-fp8-fast",
    "@cf/zai-org/glm-4.7-flash",
    "@cf/openai/gpt-oss-20b",
    "@cf/qwen/qwen2.5-72b-instruct",
    "@cf/meta/llama-3.1-8b-instruct-fast",
]
_OAI_EXCLUDED_MODEL_TAGS = ("embed", "whisper", "tts", "dall-e", "moderation", "rerank")


def fetch_provider_models(
    provider: str,
    *,
    api_key: str = "",
    account_id: str = "",
    base_url: str = "",
) -> list[dict]:
    """Fetch or list available chat models for the given provider."""
    if provider == "gemini":
        if not api_key.strip():
            raise ValueError("Please enter or save a Gemini API key first.")
        key_clean = api_key.strip()
        key_fp = _key_fingerprint(key_clean)
        client = genai.Client(api_key=key_clean)
        discovered = _discover_gemini_models(client, key_fp)
        return [
            {"id": "auto", "label": "Auto (Quota Rolling — Recommended)"},
            *[{"id": m, "label": m} for m in discovered],
        ]

    if provider == "openai_compatible":
        clean_url = base_url.strip().rstrip("/")
        if not clean_url:
            raise ValueError("Base URL is required to fetch OpenAI-compatible models.")
        headers = {}
        if api_key.strip():
            headers["Authorization"] = f"Bearer {api_key.strip()}"
        res = requests.get(f"{clean_url}/models", headers=headers, timeout=10)
        res.raise_for_status()
        payload = res.json()
        raw_items = payload.get("data", []) if isinstance(payload, dict) else []
        model_ids: list[str] = []
        seen: set[str] = set()
        for item in raw_items:
            if not isinstance(item, dict):
                continue
            mid = (item.get("id") or "").strip()
            if not mid:
                continue
            lower_mid = mid.lower()
            if any(tag in lower_mid for tag in _OAI_EXCLUDED_MODEL_TAGS):
                continue
            if mid not in seen:
                seen.add(mid)
                model_ids.append(mid)
        model_ids.sort()
        return [{"id": m, "label": m} for m in model_ids]

    if provider == "cloudflare":
        return [{"id": m, "label": m} for m in _CF_PRESET_MODELS]

    raise ValueError(f"Unsupported AI provider: {provider}")


def user_has_role_configured(user, role="note") -> bool:
    """Return True if the user has valid credentials configured for the role's selected provider."""
    if not user:
        return False
    provider = _get_role_provider(user, role)
    prefix = "router" if role == "router" else "note"
    if provider == "cloudflare":
        return bool(
            getattr(user, f"{prefix}_cf_account_id_encrypted", None)
            and getattr(user, f"{prefix}_cf_api_token_encrypted", None)
        )
    if provider == "openai_compatible":
        base_url = (getattr(user, f"{prefix}_oai_base_url", None) or "").strip()
        model = (getattr(user, f"{prefix}_ai_model", None) or "").strip()
        return bool(base_url and model)
    return bool(getattr(user, f"{prefix}_gemini_key_encrypted", None))


def _ask_cloudflare(
    prompt_or_messages,
    account_id,
    api_token,
    model,
    system_instruction=None,
    timeout: int = 180,
):
    """Send a chat completion request to Cloudflare Workers AI for the exact configured model."""
    if not account_id or not api_token or not model:
        return None

    messages = []
    if system_instruction:
        messages.append({"role": "system", "content": system_instruction})

    if isinstance(prompt_or_messages, list):
        if prompt_or_messages and isinstance(prompt_or_messages[0], dict):
            messages.extend(prompt_or_messages)
        elif prompt_or_messages:
            messages.append({"role": "user", "content": str(prompt_or_messages[0])})
    else:
        messages.append({"role": "user", "content": str(prompt_or_messages)})

    headers = {
        "Authorization": f"Bearer {api_token}",
        "Content-Type": "application/json",
    }
    url = f"https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/run/{model}"
    try:
        res = requests.post(
            url,
            headers=headers,
            json={"messages": messages, "max_tokens": 4096},
            timeout=(10, timeout),
        )
        if res.status_code != 200:
            logger.warning(
                "[_ask_cloudflare] Model '%s' returned HTTP %s: %s",
                model, res.status_code, res.text[:200],
            )
            return None
        data = res.json()
        result = data.get("result") or {}
        text = result.get("response")
        if not text and isinstance(result.get("choices"), list) and result["choices"]:
            text = (result["choices"][0].get("message") or {}).get("content")
        return text or None
    except requests.exceptions.Timeout:
        raise
    except Exception as e:
        logger.warning("[_ask_cloudflare] Model '%s' failed: %s", model, e)
        return None


def _run_cloudflare_for_action(
    question,
    action,
    account_id,
    api_token,
    model,
    count=None,
    timeout: int = 180,
):
    """Execute an ask_gemini action via Cloudflare Workers AI and format the response."""
    prompt_map = {
        "create_note": NOTE_CREATION_PROMPT,
        "note_action": NOTE_ACTION_PROMPT,
        "metadata": NOTE_CREATION_PROMPT,
        "batch_summary": BATCH_SUMMARY_PROMPT,
        "summarize": ACTION_SUMMARIZE_PROMPT,
        "create_flashcards": FLASHCARD_CREATION_PROMPT,
        "create_quiz": QUIZ_CREATION_PROMPT,
        "format_note": NOTE_FORMATTING_PROMPT,
        "edit_note": NOTE_EDITING_PROMPT,
    }
    prompt_prefix = prompt_map.get(action)
    if not prompt_prefix:
        return None

    if action in {"create_flashcards", "create_quiz"} and count:
        prompt_prefix = f"{prompt_prefix}\nGenerate exactly {count} items."

    user_text = question[0] if isinstance(question, list) and question else question
    text = _ask_cloudflare(
        f"prompt: {user_text}",
        account_id,
        api_token,
        model=model,
        system_instruction=prompt_prefix,
        timeout=timeout,
    )
    if not text:
        return None

    if action == "note_action":
        return md_to_html(text), text
    if action == "create_flashcards":
        parsed = parse_json_object(
            text, "Flashcard generation returned invalid format.", allow_list=True
        )
        if is_ai_error(parsed) or not isinstance(parsed, list):
            return None
        return parsed
    if action == "create_quiz":
        parsed = parse_json_object(
            text, "quiz generation returned invalid format.", allow_list=True
        )
        if is_ai_error(parsed) or not isinstance(parsed, list):
            return None
        return parsed
    return text


def _ask_openai_compatible(
    messages,
    base_url: str,
    api_key: str,
    model: str,
    response_schema=None,
    json_mode: bool = False,
    max_tokens: int = 4096,
    timeout: int = 180,
):
    """Send a chat completion request to an OpenAI-compatible /chat/completions endpoint."""
    clean_url = (base_url or "").strip().rstrip("/")
    if not clean_url or not model:
        return None

    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    payload = {
        "model": model,
        "messages": messages,
        "max_tokens": max_tokens,
    }
    if response_schema is not None:
        if isinstance(response_schema, dict) and "schema" in response_schema:
            json_schema_obj = response_schema
        else:
            json_schema_obj = {"name": "nvlearn_response", "schema": response_schema}
        payload["response_format"] = {
            "type": "json_schema",
            "json_schema": json_schema_obj,
        }
    elif json_mode:
        payload["response_format"] = {"type": "json_object"}

    url = f"{clean_url}/chat/completions"
    res = requests.post(url, headers=headers, json=payload, timeout=(10, timeout))
    if res.status_code in (400, 422) and payload.get("response_format", {}).get("type") == "json_schema":
        fallback_payload = {
            **payload,
            "response_format": {"type": "json_object"},
        }
        res = requests.post(url, headers=headers, json=fallback_payload, timeout=(10, timeout))
    if res.status_code in (400, 422) and "response_format" in payload:
        retry_payload = {k: v for k, v in payload.items() if k != "response_format"}
        res = requests.post(url, headers=headers, json=retry_payload, timeout=(10, timeout))

    if res.status_code == 429:
        raise RuntimeError(f"429 rate limit exceeded: {res.text[:200]}")
    if res.status_code != 200:
        raise RuntimeError(f"HTTP {res.status_code}: {res.text[:200]}")

    data = res.json()
    choices = data.get("choices") or []
    if not choices:
        return None
    message = choices[0].get("message") or {}
    return message.get("content")


def _run_openai_compatible_for_action(
    question,
    action: str,
    base_url: str,
    api_key: str,
    model: str,
    count=None,
    timeout: int = 180,
):
    """Execute an ask_gemini action via an OpenAI-compatible endpoint and format the response."""
    prompt_map = {
        "create_note": NOTE_CREATION_PROMPT,
        "note_action": NOTE_ACTION_PROMPT,
        "metadata": NOTE_CREATION_PROMPT,
        "batch_summary": BATCH_SUMMARY_PROMPT,
        "summarize": ACTION_SUMMARIZE_PROMPT,
        "create_flashcards": FLASHCARD_CREATION_PROMPT,
        "create_quiz": QUIZ_CREATION_PROMPT,
        "format_note": NOTE_FORMATTING_PROMPT,
        "edit_note": NOTE_EDITING_PROMPT,
    }
    prompt_prefix = prompt_map.get(action)
    if not prompt_prefix:
        return None

    if action in {"create_flashcards", "create_quiz"} and count:
        prompt_prefix = f"{prompt_prefix}\nGenerate exactly {count} items."

    user_text = question[0] if isinstance(question, list) and question else question
    json_actions = {"create_note", "metadata", "create_flashcards", "create_quiz"}
    messages = [
        {"role": "system", "content": prompt_prefix},
        {"role": "user", "content": f"prompt: {user_text}"},
    ]
    text = _ask_openai_compatible(
        messages,
        base_url=base_url,
        api_key=api_key,
        model=model,
        json_mode=(action in json_actions),
        max_tokens=4096,
        timeout=timeout,
    )
    if not text:
        return None

    if action == "note_action":
        return md_to_html(text), text
    if action == "create_flashcards":
        parsed = parse_json_object(
            text, "Flashcard generation returned invalid format.", allow_list=True
        )
        if is_ai_error(parsed) or not isinstance(parsed, list):
            return ai_error(
                "invalid_json",
                "Flashcard generation failed. Please try again.",
            )
        return parsed
    if action == "create_quiz":
        parsed = parse_json_object(
            text, "quiz generation returned invalid format.", allow_list=True
        )
        if is_ai_error(parsed) or not isinstance(parsed, list):
            return ai_error(
                "invalid_json",
                "Quiz generation failed. Please try again.",
            )
        return parsed
    return text


# ── Gemini caller ────────────────────────────────────────────────────

def ask_gemini(question, action, user=None, count=None, role="note"):
    """Call the user's configured provider for the assigned role ('note' or 'router')."""
    resolved_user = _resolve_user(user)
    effective_count = count
    if effective_count is None and action in {"create_flashcards", "create_quiz"} and resolved_user:
        effective_count = getattr(resolved_user, "default_practice_count", None) or 10

    provider = _get_role_provider(resolved_user, role)
    timeout = _get_user_ai_timeout(resolved_user)

    if action == "detect_regions" and provider != "gemini":
        raise MissingAPIKeyError(
            "OCR diagram extraction requires Google Gemini selected in Note & Study Engine settings."
        )

    if provider == "openai_compatible":
        base_url, oai_key = _get_role_openai_credentials(resolved_user, role)
        model = _get_role_model(resolved_user, role)
        if not (base_url and model):
            msg = (
                "Intent Router API key is not configured. Please configure it in Settings → AI & API Key."
                if role == "router"
                else "Note & Study Engine API key is not configured. Please configure it in Settings → AI & API Key."
            )
            raise MissingAPIKeyError(msg)
        try:
            oai_result = _run_openai_compatible_for_action(
                question,
                action,
                base_url,
                oai_key,
                model,
                count=effective_count,
                timeout=timeout,
            )
            if oai_result is not None:
                return oai_result
        except requests.exceptions.Timeout:
            logger.warning("[ask_gemini] OpenAI-compatible call timed out after %ss for action='%s'.", timeout, action)
            return ai_error("timeout", _timeout_error_message(timeout))
        except Exception as e:
            if is_rate_limit_error(e):
                return {
                    "error": True,
                    "type": "rate_limit",
                    "msg": "Our AI services are experiencing high demand. Please avoid note-related requests for a few minutes.",
                }
            logger.warning("[ask_gemini] OpenAI-compatible call failed for action='%s': %s", action, e)
        return {
            "error": True,
            "type": "api_error",
            "msg": (
                f"An error occurred while processing your "
                f"{action.replace('_', ' ')} request. Please try again later."
            ),
        }

    if provider == "cloudflare":
        cf_account_id, cf_api_token = _get_role_cloudflare_credentials(resolved_user, role)
        if not (cf_account_id and cf_api_token):
            msg = (
                "Intent Router API key is not configured. Please configure it in Settings → AI & API Key."
                if role == "router"
                else "Note & Study Engine API key is not configured. Please configure it in Settings → AI & API Key."
            )
            raise MissingAPIKeyError(msg)
        cf_model = _get_role_model(resolved_user, role)
        try:
            cf_result = _run_cloudflare_for_action(
                question,
                action,
                cf_account_id,
                cf_api_token,
                model=cf_model,
                count=effective_count,
                timeout=timeout,
            )
            if cf_result is not None:
                return cf_result
        except requests.exceptions.Timeout:
            logger.warning("[ask_gemini] Cloudflare call timed out after %ss for action='%s'.", timeout, action)
            return ai_error("timeout", _timeout_error_message(timeout))
        return {
            "error": True,
            "type": "api_error",
            "msg": (
                f"An error occurred while processing your "
                f"{action.replace('_', ' ')} request. Please try again later."
            ),
        }

    client, key_fp = _get_role_gemini_session(resolved_user, role)
    if client is None:
        if action == "detect_regions":
            raise MissingAPIKeyError(
                "Gemini API key is required for image/OCR extraction. Please configure it in Settings."
            )
        msg = (
            "Intent Router API key is not configured. Please configure it in Settings → AI & API Key."
            if role == "router"
            else "Note & Study Engine API key is not configured. Please configure it in Settings → AI & API Key."
        )
        raise MissingAPIKeyError(msg)

    lite_only_actions = {"batch_summary", "metadata", "summarize"}
    selected_model = _get_role_model(resolved_user, role)
    models_to_try = (
        _get_ordered_gemini_models(client, key_fp, prefer_lite=(action in lite_only_actions))
        if selected_model == "auto"
        else [selected_model]
    )

    def build_contents(prompt_prefix, payload):
        """Format a text or multimodal [text, *images] payload into a Gemini contents list."""
        if action in {"create_flashcards", "create_quiz"} and effective_count:
            prompt_prefix = f"{prompt_prefix}\nGenerate exactly {effective_count} items."
        if isinstance(payload, list):
            text_prompt = prompt_prefix + f"prompt: {payload[0]}"
            return [text_prompt, *payload[1:]]
        return [prompt_prefix + f"prompt: {payload}"]

    last_error = None
    for model in models_to_try:
        if client is None:
            break
        try:
            if action == "create_note":
                response = client.models.generate_content(
                    model=model,
                    contents=build_contents(NOTE_CREATION_PROMPT, question),
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                    ),
                )
                return response.text

            elif action == "note_action":
                response = client.models.generate_content(
                    model=model,
                    contents=build_contents(NOTE_ACTION_PROMPT, question),
                )
                html_content = md_to_html(response.text)
                return html_content, response.text

            elif action == "metadata":
                response = client.models.generate_content(
                    model=model,
                    contents=build_contents(NOTE_CREATION_PROMPT, question),
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                    ),
                )
                return response.text

            elif action == "batch_summary":
                response = client.models.generate_content(
                    model=model,
                    contents=build_contents(BATCH_SUMMARY_PROMPT, question),
                )
                return response.text

            elif action == "summarize":
                response = client.models.generate_content(
                    model=model,
                    contents=build_contents(ACTION_SUMMARIZE_PROMPT, question),
                )
                return response.text

            elif action == "create_flashcards":
                response = client.models.generate_content(
                    model=model,
                    contents=build_contents(FLASHCARD_CREATION_PROMPT, question),
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                    ),
                )
                parsed = parse_json_object(
                    response.text,
                    "Flashcard generation returned invalid format.",
                    allow_list=True,
                )
                if is_ai_error(parsed) or not isinstance(parsed, list):
                    return ai_error(
                        "invalid_json",
                        "Flashcard generation failed. Please try again.",
                    )
                return parsed

            elif action == "create_quiz":
                response = client.models.generate_content(
                    model=model,
                    contents=build_contents(QUIZ_CREATION_PROMPT, question),
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                    ),
                )
                parsed = parse_json_object(
                    response.text,
                    "quiz generation returned invalid format.",
                    allow_list=True,
                )
                if is_ai_error(parsed) or not isinstance(parsed, list):
                    return ai_error(
                        "invalid_json",
                        "Quiz generation failed. Please try again.",
                    )
                return parsed

            elif action == "format_note":
                response = client.models.generate_content(
                    model=model,
                    contents=build_contents(NOTE_FORMATTING_PROMPT, question),
                )
                return response.text

            elif action == "edit_note":
                response = client.models.generate_content(
                    model=model,
                    contents=build_contents(NOTE_EDITING_PROMPT, question),
                    config=types.GenerateContentConfig(),
                )
                return response.text

            elif action == "detect_regions":
                response = client.models.generate_content(
                    model=model,
                    contents=build_contents(REGION_DETECTION_PROMPT, question),
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        max_output_tokens=32768,
                    ),
                )
                parsed = parse_json_object(
                    response.text,
                    "Region detection returned invalid format.",
                    allow_list=True,
                )
                if is_ai_error(parsed):
                    return parsed
                if isinstance(parsed, dict) and isinstance(parsed.get("regions"), list):
                    return parsed["regions"]
                if not isinstance(parsed, list):
                    return ai_error(
                        "invalid_json",
                        "Region detection returned invalid format.",
                    )
                return parsed

        except Exception as e:
            last_error = e
            logger.warning(
                "[ask_gemini] Model '%s' failed for action='%s': %s",
                model, action, e,
            )
            if _is_timeout_error(e):
                return ai_error("timeout", _timeout_error_message(timeout))
            if selected_model == "auto" and is_rate_limit_error(e):
                _record_gemini_rate_limit(key_fp, model, e)
            continue

    if last_error and _is_timeout_error(last_error):
        return ai_error("timeout", _timeout_error_message(timeout))

    if last_error and is_rate_limit_error(last_error):
        return {
            "error": True,
            "type": "rate_limit",
            "msg": "Our AI services are experiencing high demand. Please avoid note-related requests for a few minutes.",
        }

    return {
        "error": True,
        "type": "api_error",
        "msg": (
            f"An error occurred while processing your "
            f"{action.replace('_', ' ')} request. Please try again later."
        ),
    }