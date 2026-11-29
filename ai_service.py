"""
AI integrations — Gemini for content generation, Cloudflare Workers AI
for intent routing.

All validation helpers (is_ai_error, parse_json_object, etc.) live here
because they're only meaningful in the context of AI responses.

Env vars are read at import time; ensure `dotenv.load_dotenv()` has run
before this module is imported (app/config.py handles this on app
bootstrap).
"""

import json
import logging
import os
import re
import time

import requests
from flask import has_request_context
from flask_login import current_user
from google import genai
from google.genai import types

from app.settings.crypto import decrypt_secret
from prompts import *
from utils import md_to_html

import dotenv
dotenv.load_dotenv()

logger = logging.getLogger(__name__)


class MissingAPIKeyError(Exception):
    """Raised when no personal AI API key is configured for the requested operation."""

    def __init__(
        self,
        message="No personal AI API key configured. Please add your Gemini or Cloudflare key in Settings.",
    ):
        super().__init__(message)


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

    cf_account_id, cf_api_token = _get_cloudflare_credentials(user)
    if not (cf_account_id and cf_api_token):
        client = _get_gemini_client_for_user(user)
        if client is None:
            raise MissingAPIKeyError()

        router_prompt = (
            system_content
            + "\n\nConversation history:\n"
            + "\n".join(
                f"{m['role'].upper()}: {m['content']}" for m in messages[1:]
            )
        )
        last_err = None
        for model in ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-2.5-flash"]:
            try:
                res = client.models.generate_content(
                    model=model,
                    contents=router_prompt,
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                    ),
                )
                response_json = parse_json_object(
                    res.text,
                    "NVLearn AI is currently experiencing some errors. Please try again.",
                )
                if is_ai_error(response_json):
                    return response_json
                validation_error = validate_router_response(response_json)
                if validation_error:
                    return validation_error
                return response_json
            except Exception as e:
                last_err = e
                logger.warning("[ask_intent_router] Gemini router '%s' failed: %s", model, e)
                if is_rate_limit_error(e):
                    time.sleep(2)
                continue
        if last_err and is_rate_limit_error(last_err):
            return ai_error(
                "rate_limit",
                "NVLearn AI is receiving too many requests right now. Please wait a few minutes before trying again.",
            )
        return ai_error(
            "api_error",
            "NVLearn AI is currently experiencing some issues. Please try again shortly.",
        )

    url = (
        f"https://api.cloudflare.com/client/v4/accounts/"
        f"{cf_account_id}/ai/run/@cf/meta/llama-3.3-70b-instruct-fp8-fast"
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
        response = requests.post(url, headers=headers, json=payload)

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
                question=f"Create note on:{instruction}", action="create_note"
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
    """Return the explicitly provided user, or current_user when inside an authenticated request."""
    if user is not None:
        return user
    try:
        if has_request_context() and getattr(current_user, "is_authenticated", False):
            return current_user
    except Exception:
        pass
    return None


def _get_gemini_client_for_user(user=None):
    """Return a per-user Gemini client if the user saved a personal key, else None."""
    resolved = _resolve_user(user)
    if resolved and getattr(resolved, "gemini_api_key_encrypted", None):
        try:
            personal_key = decrypt_secret(resolved.gemini_api_key_encrypted)
            if personal_key:
                return genai.Client(api_key=personal_key)
        except Exception as e:
            logger.warning("[ai_service] Failed to use personal Gemini key: %s", e)
    return None


def _get_cloudflare_credentials(user=None):
    """Return (account_id, api_token) strictly from the user's encrypted credentials."""
    resolved = _resolve_user(user)
    if (
        resolved
        and getattr(resolved, "cf_account_id_encrypted", None)
        and getattr(resolved, "cf_api_token_encrypted", None)
    ):
        try:
            acct_id = decrypt_secret(resolved.cf_account_id_encrypted)
            api_tok = decrypt_secret(resolved.cf_api_token_encrypted)
            if acct_id and api_tok:
                return acct_id, api_tok
        except Exception as e:
            logger.warning("[ai_service] Failed to decrypt user Cloudflare credentials: %s", e)
    return None, None


def _get_provider_order(user=None):
    """Return the user's preferred AI provider order."""
    resolved = _resolve_user(user)
    order = getattr(resolved, "ai_provider_order", None) if resolved else None
    if order in {"gemini_first", "cloudflare_first", "gemini_only"}:
        return order
    return "gemini_first"


def _ask_cloudflare(prompt_or_messages, account_id, api_token, system_instruction=None):
    """Send a chat completion request to Cloudflare Workers AI with model fallback."""
    if not account_id or not api_token:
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

    cf_models = [
        "@cf/zai-org/glm-4.7-flash",
        "@cf/openai/gpt-oss-20b",
    ]
    headers = {
        "Authorization": f"Bearer {api_token}",
        "Content-Type": "application/json",
    }

    for model in cf_models:
        url = f"https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/run/{model}"
        try:
            res = requests.post(
                url,
                headers=headers,
                json={"messages": messages, "max_tokens": 4096},
                timeout=45,
            )
            if res.status_code != 200:
                logger.warning(
                    "[_ask_cloudflare] Model '%s' returned HTTP %s: %s",
                    model, res.status_code, res.text[:200],
                )
                continue
            data = res.json()
            result = data.get("result") or {}
            text = result.get("response")
            if not text and isinstance(result.get("choices"), list) and result["choices"]:
                text = (result["choices"][0].get("message") or {}).get("content")
            if text:
                return text
        except Exception as e:
            logger.warning("[_ask_cloudflare] Model '%s' failed: %s", model, e)
            continue
    return None


def _run_cloudflare_for_action(question, action, account_id, api_token, count=None):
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
        system_instruction=prompt_prefix,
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


# ── Gemini caller ────────────────────────────────────────────────────

def ask_gemini(question, action, user=None, count=None):
    """Call Gemini (with per-user credentials and Cloudflare fallback routing) for the given action."""
    resolved_user = _resolve_user(user)
    effective_count = count
    if effective_count is None and action in {"create_flashcards", "create_quiz"} and resolved_user:
        effective_count = getattr(resolved_user, "default_practice_count", None) or 10

    provider_order = _get_provider_order(resolved_user)
    client = _get_gemini_client_for_user(resolved_user)
    cf_account_id, cf_api_token = _get_cloudflare_credentials(resolved_user)
    can_use_cf = bool(cf_account_id and cf_api_token and action != "detect_regions")

    if action == "detect_regions" and client is None:
        raise MissingAPIKeyError(
            "Gemini API key is required for image/OCR extraction. Please configure it in Settings."
        )
    if provider_order == "gemini_only" and client is None:
        raise MissingAPIKeyError()
    if provider_order in {"gemini_first", "cloudflare_first"} and client is None and not can_use_cf:
        raise MissingAPIKeyError()

    if provider_order == "cloudflare_first" and can_use_cf:
        cf_result = _run_cloudflare_for_action(
            question, action, cf_account_id, cf_api_token, count=effective_count
        )
        if cf_result is not None:
            return cf_result

    lite_models = [
        "gemini-3.5-flash-lite",
        "gemini-3.1-flash-lite",
    ]

    all_models = [
        "gemini-4-hydrogen",
        "gemini-3.8-flash",
        "gemini-3.6-flash",
        "gemini-3-flash-preview",
        "gemini-2.5-flash",
        "gemini-3.5-flash-lite",
        "gemini-3.1-flash-lite",
    ]

    lite_only_actions = {"batch_summary", "metadata", "summarize"}
    models_to_try = lite_models if action in lite_only_actions else all_models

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
            if is_rate_limit_error(e):
                time.sleep(2)
            continue

    if provider_order != "gemini_only" and can_use_cf:
        cf_result = _run_cloudflare_for_action(
            question, action, cf_account_id, cf_api_token, count=effective_count
        )
        if cf_result is not None:
            return cf_result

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