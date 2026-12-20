"""User settings, role-based AI configuration, break preferences, and admin auth mode routes."""

import asyncio
import logging
import os
import re
import secrets
import time

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, JSONResponse
from google import genai
from google.genai import types
import requests
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from email_service import send_email_threaded

from ..config import Config
from ..core.auth import require_user
from ..core.context import app_config_var
from ..core.database import get_db
from ..core.rate_limit import limit_by_user
from ..core.security import check_password_hash, generate_password_hash
from ..core.templates import render_template
from ..models import SystemConfig, User
from .crypto import decrypt_secret, encrypt_secret

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/settings")

EMAIL_REGEX = re.compile(
    r"^[a-zA-Z0-9.!#$%&'*+/=?^_`{|}~-]+@"
    r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?"
    r"(?:\.[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?)*"
    r"\.[a-zA-Z]{2,}$"
)
OTP_TTL_SECONDS = 600


async def _json_body(request: Request) -> dict:
    try:
        data = await request.json()
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _is_valid_email(email: str) -> bool:
    """Validate email format, length, and dot placement."""
    if not email or len(email) > 100:
        return False
    if ".." in email or email.startswith(".") or ".@" in email:
        return False
    return bool(EMAIL_REGEX.match(email))


def _clear_email_change_session(request: Request) -> None:
    request.session.pop("pending_email", None)
    request.session.pop("email_change_otp", None)
    request.session.pop("email_change_expires", None)


def _mask_gemini_key(key: str) -> str:
    if not key:
        return ""
    return f"AIza••••{key[-4:]}" if len(key) > 4 else "AIza••••"


def _mask_cf_account(account_id: str) -> str:
    if not account_id:
        return ""
    if len(account_id) > 8:
        return f"{account_id[:4]}••••{account_id[-4:]}"
    return "••••"


def _mask_oai_key(key: str) -> str:
    if not key:
        return ""
    return f"••••{key[-4:]}" if len(key) > 4 else "••••"


def _default_model_for(provider: str, role: str) -> str:
    if provider == "gemini":
        return "auto"
    if provider == "cloudflare":
        return (
            "@cf/zai-org/glm-4.7-flash"
            if role == "router"
            else "@cf/meta/llama-3.3-70b-instruct-fp8-fast"
        )
    return ""


def _get_role_attrs(role: str) -> dict[str, str]:
    prefix = "router" if role == "router" else "note"
    return {
        "provider": f"{prefix}_ai_provider",
        "gemini": f"{prefix}_gemini_key_encrypted",
        "cf_acct": f"{prefix}_cf_account_id_encrypted",
        "cf_tok": f"{prefix}_cf_api_token_encrypted",
        "model": f"{prefix}_ai_model",
        "oai_url": f"{prefix}_oai_base_url",
        "oai_key": f"{prefix}_oai_key_encrypted",
    }


@router.get("/", response_class=HTMLResponse, name="settings_index")
def settings(
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_user),
):
    """Render the user settings page."""
    from ai_service import user_has_role_configured

    note_provider = current_user.note_ai_provider or "gemini"
    note_gemini = (
        decrypt_secret(current_user.note_gemini_key_encrypted)
        if current_user.note_gemini_key_encrypted
        else None
    )
    note_cf_acct = (
        decrypt_secret(current_user.note_cf_account_id_encrypted)
        if current_user.note_cf_account_id_encrypted
        else None
    )
    note_cf_tok = (
        decrypt_secret(current_user.note_cf_api_token_encrypted)
        if current_user.note_cf_api_token_encrypted
        else None
    )
    note_oai_url = current_user.note_oai_base_url or ""
    note_oai_key = (
        decrypt_secret(current_user.note_oai_key_encrypted)
        if current_user.note_oai_key_encrypted
        else None
    )
    note_model = (current_user.note_ai_model or "").strip() or _default_model_for(
        note_provider, "note"
    )
    note_configured = user_has_role_configured(current_user, "note")

    router_provider = current_user.router_ai_provider or "gemini"
    router_gemini = (
        decrypt_secret(current_user.router_gemini_key_encrypted)
        if current_user.router_gemini_key_encrypted
        else None
    )
    router_cf_acct = (
        decrypt_secret(current_user.router_cf_account_id_encrypted)
        if current_user.router_cf_account_id_encrypted
        else None
    )
    router_cf_tok = (
        decrypt_secret(current_user.router_cf_api_token_encrypted)
        if current_user.router_cf_api_token_encrypted
        else None
    )
    router_oai_url = current_user.router_oai_base_url or ""
    router_oai_key = (
        decrypt_secret(current_user.router_oai_key_encrypted)
        if current_user.router_oai_key_encrypted
        else None
    )
    router_model = (current_user.router_ai_model or "").strip() or _default_model_for(
        router_provider, "router"
    )
    router_configured = user_has_role_configured(current_user, "router")

    config = SystemConfig.get_config(db)
    app_cfg = app_config_var.get() or Config
    return render_template(
        request,
        "settings.html",
        user=current_user,
        note_provider=note_provider,
        note_model=note_model,
        note_configured=note_configured,
        note_has_gemini=bool(note_gemini),
        note_gemini_mask=_mask_gemini_key(note_gemini or ""),
        note_has_cf=bool(note_cf_acct and note_cf_tok),
        note_cf_account_mask=_mask_cf_account(note_cf_acct or ""),
        note_oai_url=note_oai_url,
        note_has_oai_key=bool(note_oai_key),
        note_oai_key_mask=_mask_oai_key(note_oai_key or ""),
        note_has_oai=bool(note_oai_url and (current_user.note_ai_model or "").strip()),
        router_provider=router_provider,
        router_model=router_model,
        router_configured=router_configured,
        router_has_gemini=bool(router_gemini),
        router_gemini_mask=_mask_gemini_key(router_gemini or ""),
        router_has_cf=bool(router_cf_acct and router_cf_tok),
        router_cf_account_mask=_mask_cf_account(router_cf_acct or ""),
        router_oai_url=router_oai_url,
        router_has_oai_key=bool(router_oai_key),
        router_oai_key_mask=_mask_oai_key(router_oai_key or ""),
        router_has_oai=bool(router_oai_url and (current_user.router_ai_model or "").strip()),
        auto_metadata_enabled=(
            True
            if current_user.auto_metadata_enabled is None
            else current_user.auto_metadata_enabled
        ),
        custom_ai_instructions=current_user.custom_ai_instructions or "",
        default_practice_count=current_user.default_practice_count or 10,
        ai_request_timeout=getattr(current_user, "ai_request_timeout", None)
        or getattr(app_cfg, "AI_REQUEST_TIMEOUT", 180),
        ai_context_window=getattr(current_user, "ai_context_window", None)
        or getattr(app_cfg, "MAX_CONTEXT_TOKENS", 6000),
        break_enabled=(
            True
            if getattr(current_user, "break_enabled", None) is None
            else bool(current_user.break_enabled)
        ),
        break_interval_minutes=getattr(current_user, "break_interval_minutes", None) or 25,
        break_duration_minutes=getattr(current_user, "break_duration_minutes", None) or 1,
        break_sound_enabled=(
            True
            if getattr(current_user, "break_sound_enabled", None) is None
            else bool(current_user.break_sound_enabled)
        ),
        is_admin=bool(current_user.is_admin),
        smtp_email=config.smtp_email or "",
        has_smtp_password=bool(config.smtp_app_password_encrypted),
        has_env_smtp=bool(os.getenv("EMAIL") and os.getenv("APP_PASSWORD")),
    )


@router.post("/update-username", name="update_username")
async def update_username(
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_user),
):
    """Update the authenticated user's display username."""
    data = await _json_body(request)
    new_username = (data.get("username") or "").strip()
    if not new_username:
        return JSONResponse(
            {"status": "error", "message": "Username cannot be empty."}, status_code=400
        )
    if len(new_username) > 250:
        return JSONResponse(
            {"status": "error", "message": "Username must be 250 characters or fewer."},
            status_code=400,
        )

    existing = db.scalars(
        select(User).where(User.name == new_username, User.id != current_user.id)
    ).first()
    if existing:
        return JSONResponse(
            {"status": "error", "message": "That username is already taken."},
            status_code=400,
        )

    try:
        current_user.name = new_username
        db.commit()
        return JSONResponse(
            {
                "status": "success",
                "message": "Username updated.",
                "username": current_user.name,
            }
        )
    except SQLAlchemyError as e:
        db.rollback()
        logger.error("[settings.update_username] DB error: %s", e)
        return JSONResponse(
            {"status": "error", "message": "Could not update username."}, status_code=500
        )


@router.post("/request-email-change", name="request_email_change")
async def request_email_change(
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_user),
):
    """Validate a new email address and send a 6-digit verification OTP."""
    data = await _json_body(request)
    new_email = (data.get("email") or "").strip().lower()
    if not _is_valid_email(new_email):
        return JSONResponse(
            {"status": "error", "message": "Please enter a valid email address."},
            status_code=400,
        )

    if new_email == (current_user.email or "").strip().lower():
        return JSONResponse(
            {"status": "error", "message": "New email must differ from your current email."},
            status_code=400,
        )

    existing = db.scalars(
        select(User).where(User.email == new_email, User.id != current_user.id)
    ).first()
    if existing:
        return JSONResponse(
            {"status": "error", "message": "That email address is already registered."},
            status_code=400,
        )

    config = SystemConfig.get_config(db)
    if not (config.allow_separate_accounts and config.require_email_confirmation):
        try:
            current_user.email = new_email
            db.commit()
            _clear_email_change_session(request)
            return JSONResponse(
                {
                    "status": "success",
                    "requires_verification": False,
                    "email": current_user.email,
                    "message": "Email updated.",
                }
            )
        except SQLAlchemyError as e:
            db.rollback()
            logger.error("[settings.request_email_change] DB error: %s", e)
            return JSONResponse(
                {"status": "error", "message": "Could not update email."}, status_code=500
            )

    otp = f"{secrets.randbelow(1000000):06d}"
    request.session["pending_email"] = new_email
    request.session["email_change_otp"] = otp
    request.session["email_change_expires"] = time.time() + OTP_TTL_SECONDS

    sent = send_email_threaded(
        new_email,
        "Verify your new NVLearn email",
        f"Your 6-digit verification code is: {otp}\n\nThis code expires in 10 minutes.",
    )
    if not sent:
        _clear_email_change_session(request)
        return JSONResponse(
            {"status": "error", "message": "Failed to send verification email."},
            status_code=500,
        )

    return JSONResponse(
        {
            "status": "success",
            "requires_verification": True,
            "message": "Verification code sent to your new email.",
        }
    )


@router.post("/verify-email-change", name="verify_email_change")
async def verify_email_change(
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_user),
):
    """Verify the 6-digit OTP and commit the pending email change."""
    data = await _json_body(request)
    code = str(data.get("code") or "").strip()

    pending_email = request.session.get("pending_email")
    stored_otp = request.session.get("email_change_otp")
    expires_at = request.session.get("email_change_expires")

    if not pending_email or not stored_otp or not expires_at:
        return JSONResponse(
            {"status": "error", "message": "No pending email change found."},
            status_code=400,
        )

    if time.time() > float(expires_at):
        _clear_email_change_session(request)
        return JSONResponse(
            {
                "status": "error",
                "message": "Verification code has expired. Please request a new one.",
            },
            status_code=400,
        )

    if not secrets.compare_digest(code, str(stored_otp)):
        return JSONResponse(
            {"status": "error", "message": "Invalid verification code."}, status_code=400
        )

    existing = db.scalars(
        select(User).where(User.email == pending_email, User.id != current_user.id)
    ).first()
    if existing:
        _clear_email_change_session(request)
        return JSONResponse(
            {"status": "error", "message": "That email address is already registered."},
            status_code=400,
        )

    try:
        current_user.email = pending_email
        db.commit()
        _clear_email_change_session(request)
        return JSONResponse(
            {
                "status": "success",
                "message": "Email updated successfully.",
                "email": current_user.email,
            }
        )
    except SQLAlchemyError as e:
        db.rollback()
        logger.error("[settings.verify_email_change] DB error: %s", e)
        return JSONResponse(
            {"status": "error", "message": "Could not update email."}, status_code=500
        )


@router.post("/cancel-email-change", name="cancel_email_change")
def cancel_email_change(
    request: Request,
    current_user: User = Depends(require_user),
):
    """Clear any pending email change state from the session."""
    _clear_email_change_session(request)
    return JSONResponse({"status": "success"})


@router.post("/change-password", name="change_password")
async def change_password(
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_user),
):
    """Verify the current password and update to a new hashed password."""
    data = await _json_body(request)
    current_password = data.get("current_password") or ""
    new_password = data.get("new_password") or ""
    confirm_password = data.get("confirm_password") or ""

    if not current_password or not check_password_hash(current_user.password, current_password):
        return JSONResponse(
            {"status": "error", "message": "Current password is incorrect."},
            status_code=400,
        )

    if len(new_password) < 6:
        return JSONResponse(
            {"status": "error", "message": "New password must be at least 6 characters long."},
            status_code=400,
        )

    if new_password != confirm_password:
        return JSONResponse(
            {"status": "error", "message": "New passwords do not match."}, status_code=400
        )

    if check_password_hash(current_user.password, new_password):
        return JSONResponse(
            {"status": "error", "message": "New password must differ from your current password."},
            status_code=400,
        )

    try:
        current_user.password = generate_password_hash(
            new_password, method="pbkdf2:sha256", salt_length=16
        )
        db.commit()
        return JSONResponse(
            {"status": "success", "message": "Password updated successfully."}
        )
    except SQLAlchemyError as e:
        db.rollback()
        logger.error("[settings.change_password] DB error: %s", e)
        return JSONResponse(
            {"status": "error", "message": "Could not update password."}, status_code=500
        )


@router.post(
    "/fetch-role-models",
    name="fetch_role_models",
    dependencies=[Depends(limit_by_user("fetch_role_models", 10, 60))],
)
async def fetch_role_models(
    request: Request,
    current_user: User = Depends(require_user),
):
    """Fetch available models for an AI role's selected provider."""
    data = await _json_body(request)
    role = data.get("role")
    provider = data.get("provider")
    if role not in {"note", "router"}:
        return JSONResponse(
            {"ok": False, "status": "error", "error": "Invalid AI role.", "message": "Invalid AI role."},
            status_code=400,
        )
    if provider not in {"gemini", "cloudflare", "openai_compatible"}:
        return JSONResponse(
            {"ok": False, "status": "error", "error": "Invalid AI provider.", "message": "Invalid AI provider."},
            status_code=400,
        )

    attrs = _get_role_attrs(role)
    api_key = (data.get("api_key") or "").strip()
    account_id = (data.get("account_id") or "").strip()
    base_url = (data.get("base_url") or "").strip()

    if provider == "gemini" and not api_key:
        enc = getattr(current_user, attrs["gemini"], None)
        api_key = decrypt_secret(enc) or "" if enc else ""
    elif provider == "cloudflare":
        if not account_id:
            enc_acct = getattr(current_user, attrs["cf_acct"], None)
            account_id = decrypt_secret(enc_acct) or "" if enc_acct else ""
        if not api_key:
            enc_tok = getattr(current_user, attrs["cf_tok"], None)
            api_key = decrypt_secret(enc_tok) or "" if enc_tok else ""
    elif provider == "openai_compatible":
        if not base_url:
            base_url = (getattr(current_user, attrs["oai_url"], None) or "").strip()
        if not api_key:
            enc_oai = getattr(current_user, attrs["oai_key"], None)
            api_key = decrypt_secret(enc_oai) or "" if enc_oai else ""

    if provider == "gemini" and not api_key:
        return JSONResponse(
            {
                "ok": False,
                "status": "error",
                "error": "Please enter or save a Gemini API key first.",
                "message": "Please enter or save a Gemini API key first.",
            },
            status_code=400,
        )
    if provider == "openai_compatible" and not base_url:
        return JSONResponse(
            {
                "ok": False,
                "status": "error",
                "error": "Base URL is required to fetch OpenAI-compatible models.",
                "message": "Base URL is required to fetch OpenAI-compatible models.",
            },
            status_code=400,
        )

    try:
        from ai_service import fetch_provider_models

        models = await asyncio.to_thread(
            fetch_provider_models,
            provider,
            api_key=api_key,
            account_id=account_id,
            base_url=base_url,
        )
        return JSONResponse({"ok": True, "status": "success", "models": models})
    except Exception as e:
        logger.exception("[settings.fetch_role_models] %s/%s failed: %s", role, provider, e)
        err_msg = "Unable to fetch models from the provider. Please check your credentials and endpoint URL."
        return JSONResponse(
            {"ok": False, "status": "error", "error": err_msg, "message": err_msg},
            status_code=400,
        )


@router.post("/save-ai-role", name="save_ai_role")
async def save_ai_role(
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_user),
):
    """Save the provider selection, model, and encrypted credentials for an AI role."""
    data = await _json_body(request)
    role = data.get("role")
    provider = data.get("provider")
    if role not in {"note", "router"}:
        return JSONResponse({"status": "error", "message": "Invalid AI role."}, status_code=400)
    if provider not in {"gemini", "cloudflare", "openai_compatible"}:
        return JSONResponse(
            {"status": "error", "message": "Invalid AI provider."}, status_code=400
        )

    attrs = _get_role_attrs(role)
    role_label = "Intent Router" if role == "router" else "Note & Study Engine"
    model = (data.get("model") or "").strip()
    mask = ""

    if provider == "gemini":
        api_key = (data.get("gemini_api_key") or "").strip()
        existing_enc = getattr(current_user, attrs["gemini"], None)
        if not api_key and not existing_enc:
            return JSONResponse(
                {"status": "error", "message": f"Please enter a Gemini API key for {role_label}."},
                status_code=400,
            )
        if api_key:
            setattr(current_user, attrs["gemini"], encrypt_secret(api_key))
            mask = _mask_gemini_key(api_key)
        else:
            existing_plain = decrypt_secret(existing_enc) or ""
            mask = _mask_gemini_key(existing_plain)
        model = model or "auto"
        setattr(current_user, attrs["model"], model)
    elif provider == "cloudflare":
        account_id = (data.get("cf_account_id") or "").strip()
        api_token = (data.get("cf_api_token") or "").strip()
        existing_acct = getattr(current_user, attrs["cf_acct"], None)
        existing_tok = getattr(current_user, attrs["cf_tok"], None)
        if not ((account_id and api_token) or (existing_acct and existing_tok)):
            return JSONResponse(
                {
                    "status": "error",
                    "message": f"Both Account ID and API Token are required for {role_label}.",
                },
                status_code=400,
            )
        if not model:
            return JSONResponse(
                {
                    "status": "error",
                    "message": f"Please select or enter a Cloudflare model ID for {role_label}.",
                },
                status_code=400,
            )
        if account_id:
            setattr(current_user, attrs["cf_acct"], encrypt_secret(account_id))
            mask = _mask_cf_account(account_id)
        else:
            mask = _mask_cf_account(decrypt_secret(existing_acct) or "")
        if api_token:
            setattr(current_user, attrs["cf_tok"], encrypt_secret(api_token))
        setattr(current_user, attrs["model"], model)
    else:
        base_url = (data.get("oai_base_url") or data.get("base_url") or "").strip().rstrip("/")
        oai_key = (data.get("oai_api_key") or data.get("api_key") or "").strip()
        if not base_url or not (base_url.startswith("http://") or base_url.startswith("https://")):
            return JSONResponse(
                {
                    "status": "error",
                    "message": f"Please enter a valid http(s) Base URL for {role_label}.",
                },
                status_code=400,
            )
        if not model:
            return JSONResponse(
                {
                    "status": "error",
                    "message": f"Please enter or fetch a model ID for {role_label}.",
                },
                status_code=400,
            )
        setattr(current_user, attrs["oai_url"], base_url)
        setattr(current_user, attrs["model"], model)
        if oai_key:
            setattr(current_user, attrs["oai_key"], encrypt_secret(oai_key))
            mask = _mask_oai_key(oai_key)
        else:
            existing_oai_enc = getattr(current_user, attrs["oai_key"], None)
            mask = _mask_oai_key(decrypt_secret(existing_oai_enc) or "") if existing_oai_enc else ""

    try:
        setattr(current_user, attrs["provider"], provider)
        db.commit()
        return JSONResponse(
            {
                "status": "success",
                "message": f"{role_label} settings saved.",
                "provider": provider,
                "model": model,
                "configured": True,
                "mask": mask,
            }
        )
    except SQLAlchemyError as e:
        db.rollback()
        logger.error("[settings.save_ai_role] DB error: %s", e)
        return JSONResponse(
            {"status": "error", "message": "Could not save AI settings."}, status_code=500
        )


@router.post(
    "/test-ai-role",
    name="test_ai_role",
    dependencies=[Depends(limit_by_user("test_ai_role", 10, 60))],
)
async def test_ai_role(
    request: Request,
    current_user: User = Depends(require_user),
):
    """Verify submitted or saved credentials for an AI role ('note' or 'router')."""
    data = await _json_body(request)
    role = data.get("role")
    provider = data.get("provider")
    if role not in {"note", "router"}:
        return JSONResponse({"status": "error", "message": "Invalid AI role."}, status_code=400)
    if provider not in {"gemini", "cloudflare", "openai_compatible"}:
        return JSONResponse(
            {"status": "error", "message": "Invalid AI provider."}, status_code=400
        )

    attrs = _get_role_attrs(role)
    submitted_model = (data.get("model") or "").strip()

    if provider == "gemini":
        api_key = (data.get("gemini_api_key") or "").strip()
        if not api_key:
            enc = getattr(current_user, attrs["gemini"], None)
            api_key = decrypt_secret(enc) or "" if enc else ""
        if not api_key:
            return JSONResponse(
                {"status": "error", "message": "Please enter or save a Gemini API key first."},
                status_code=400,
            )

        def _test_gemini():
            test_client = genai.Client(api_key=api_key)
            target_model = submitted_model if (submitted_model and submitted_model != "auto") else ""
            if not target_model:
                saved_model = (getattr(current_user, attrs["model"], None) or "").strip()
                if (
                    saved_model
                    and saved_model != "auto"
                    and getattr(current_user, attrs["provider"], None) == "gemini"
                ):
                    target_model = saved_model
                else:
                    from ai_service import _get_ordered_gemini_models, _key_fingerprint

                    discovered = _get_ordered_gemini_models(test_client, _key_fingerprint(api_key))
                    target_model = discovered[0] if discovered else "gemini-2.5-flash"
            test_client.models.generate_content(
                model=target_model,
                contents="Reply with OK",
                config=types.GenerateContentConfig(max_output_tokens=5),
            )
            return target_model

        try:
            target_model = await asyncio.to_thread(_test_gemini)
            return JSONResponse(
                {"status": "success", "message": f"Gemini ({target_model}) verified successfully."}
            )
        except Exception as e:
            logger.exception("[settings.test_ai_role] Gemini failed: %s", e)
            return JSONResponse(
                {
                    "status": "error",
                    "message": "Connection test failed. Please verify your credentials, endpoint URL, and selected model, then try again.",
                },
                status_code=400,
            )

    if provider == "cloudflare":
        account_id = (data.get("cf_account_id") or "").strip()
        api_token = (data.get("cf_api_token") or "").strip()
        if not account_id:
            enc_acct = getattr(current_user, attrs["cf_acct"], None)
            account_id = decrypt_secret(enc_acct) or "" if enc_acct else ""
        if not api_token:
            enc_tok = getattr(current_user, attrs["cf_tok"], None)
            api_token = decrypt_secret(enc_tok) or "" if enc_tok else ""

        if not account_id or not api_token:
            return JSONResponse(
                {"status": "error", "message": "Please enter or save both Account ID and API Token first."},
                status_code=400,
            )

        target_model = (
            submitted_model
            or (
                getattr(current_user, attrs["model"], None)
                if getattr(current_user, attrs["provider"], None) == "cloudflare"
                else None
            )
            or _default_model_for("cloudflare", role)
        )

        url = f"https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/run/{target_model}"
        try:
            res = await asyncio.to_thread(
                requests.post,
                url,
                headers={
                    "Authorization": f"Bearer {api_token}",
                    "Content-Type": "application/json",
                },
                json={
                    "messages": [{"role": "user", "content": "Reply with OK"}],
                    "max_tokens": 5,
                },
                timeout=20,
            )
            if res.status_code != 200:
                logger.warning(
                    "[settings.test_ai_role] Cloudflare returned HTTP %s: %s",
                    res.status_code,
                    res.text[:200],
                )
                return JSONResponse(
                    {
                        "status": "error",
                        "message": "Connection test failed. Please verify your credentials, endpoint URL, and selected model, then try again.",
                    },
                    status_code=400,
                )
            return JSONResponse(
                {
                    "status": "success",
                    "message": f"Cloudflare Workers AI ({target_model}) verified successfully.",
                }
            )
        except Exception as e:
            logger.exception("[settings.test_ai_role] Cloudflare failed: %s", e)
            return JSONResponse(
                {
                    "status": "error",
                    "message": "Connection test failed. Please verify your credentials, endpoint URL, and selected model, then try again.",
                },
                status_code=400,
            )

    base_url = (data.get("oai_base_url") or data.get("base_url") or "").strip().rstrip("/")
    if not base_url:
        base_url = (getattr(current_user, attrs["oai_url"], None) or "").strip().rstrip("/")
    oai_key = (data.get("oai_api_key") or data.get("api_key") or "").strip()
    if not oai_key:
        enc_oai = getattr(current_user, attrs["oai_key"], None)
        oai_key = decrypt_secret(enc_oai) or "" if enc_oai else ""
    target_model = (
        submitted_model
        or (
            getattr(current_user, attrs["model"], None)
            if getattr(current_user, attrs["provider"], None) == "openai_compatible"
            else None
        )
        or ""
    )

    if not base_url:
        return JSONResponse(
            {"status": "error", "message": "Please enter or save a Base URL first."},
            status_code=400,
        )
    if not target_model:
        return JSONResponse(
            {"status": "error", "message": "Please select or enter a model ID first."},
            status_code=400,
        )

    try:
        from ai_service import _ask_openai_compatible

        await asyncio.to_thread(
            _ask_openai_compatible,
            [{"role": "user", "content": "Reply with OK"}],
            base_url=base_url,
            api_key=oai_key,
            model=target_model,
            max_tokens=5,
        )
        return JSONResponse(
            {
                "status": "success",
                "message": f"OpenAI-Compatible ({target_model}) verified successfully.",
            }
        )
    except Exception as e:
        logger.exception("[settings.test_ai_role] OpenAI-Compatible failed: %s", e)
        return JSONResponse(
            {
                "status": "error",
                "message": "Connection test failed. Please verify your credentials, endpoint URL, and selected model, then try again.",
            },
            status_code=400,
        )


@router.post("/remove-ai-role", name="remove_ai_role")
async def remove_ai_role(
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_user),
):
    """Clear all saved API credentials and model selection for an AI role."""
    data = await _json_body(request)
    role = data.get("role")
    if role not in {"note", "router"}:
        return JSONResponse({"status": "error", "message": "Invalid AI role."}, status_code=400)

    attrs = _get_role_attrs(role)
    role_label = "Intent Router" if role == "router" else "Note & Study Engine"
    try:
        setattr(current_user, attrs["gemini"], None)
        setattr(current_user, attrs["cf_acct"], None)
        setattr(current_user, attrs["cf_tok"], None)
        setattr(current_user, attrs["model"], None)
        setattr(current_user, attrs["oai_url"], None)
        setattr(current_user, attrs["oai_key"], None)
        db.commit()
        return JSONResponse(
            {"status": "success", "message": f"{role_label} credentials removed."}
        )
    except SQLAlchemyError as e:
        db.rollback()
        logger.error("[settings.remove_ai_role] DB error: %s", e)
        return JSONResponse(
            {"status": "error", "message": "Could not remove AI credentials."}, status_code=500
        )


@router.post("/save-ai-preferences", name="save_ai_preferences")
async def save_ai_preferences(
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_user),
):
    """Save auto-metadata toggle, custom study instructions, practice count, timeout, and context window."""
    data = await _json_body(request)
    auto_metadata = data.get("auto_metadata_enabled")
    custom_instructions = (data.get("custom_ai_instructions") or "").strip()[:500]
    practice_count = data.get("default_practice_count")
    raw_timeout = data.get("ai_request_timeout")
    raw_context_window = data.get("ai_context_window")

    try:
        practice_count_int = int(practice_count)
    except (TypeError, ValueError):
        return JSONResponse(
            {"status": "error", "message": "Invalid practice count."}, status_code=400
        )

    if practice_count_int not in {5, 10, 15}:
        return JSONResponse(
            {"status": "error", "message": "Default practice count must be 5, 10, or 15."},
            status_code=400,
        )

    app_cfg = app_config_var.get() or Config
    if raw_timeout is None or raw_timeout == "":
        timeout_int = getattr(app_cfg, "AI_REQUEST_TIMEOUT", 180)
    else:
        try:
            timeout_int = int(raw_timeout)
        except (TypeError, ValueError):
            return JSONResponse(
                {
                    "status": "error",
                    "message": "AI response timeout must be a whole number (15–600 seconds).",
                },
                status_code=400,
            )
        if not (15 <= timeout_int <= 600):
            return JSONResponse(
                {
                    "status": "error",
                    "message": "AI response timeout must be between 15 and 600 seconds.",
                },
                status_code=400,
            )

    if raw_context_window is None or raw_context_window == "":
        context_window_int = getattr(app_cfg, "MAX_CONTEXT_TOKENS", 6000)
    else:
        try:
            context_window_int = int(raw_context_window)
        except (TypeError, ValueError):
            return JSONResponse(
                {
                    "status": "error",
                    "message": "AI context window must be a whole number (2,048–131,072 tokens).",
                },
                status_code=400,
            )
        if not (2048 <= context_window_int <= 131072):
            return JSONResponse(
                {
                    "status": "error",
                    "message": "AI context window must be between 2,048 and 131,072 tokens.",
                },
                status_code=400,
            )

    try:
        current_user.auto_metadata_enabled = bool(auto_metadata)
        current_user.custom_ai_instructions = custom_instructions or None
        current_user.default_practice_count = practice_count_int
        current_user.ai_request_timeout = timeout_int
        current_user.ai_context_window = context_window_int
        db.commit()
        return JSONResponse(
            {
                "status": "success",
                "message": "AI preferences saved.",
                "ai_request_timeout": timeout_int,
                "ai_context_window": context_window_int,
            }
        )
    except SQLAlchemyError as e:
        db.rollback()
        logger.error("[settings.save_ai_preferences] DB error: %s", e)
        return JSONResponse(
            {"status": "error", "message": "Could not save AI preferences."}, status_code=500
        )


@router.post("/save-break-preferences", name="save_break_preferences")
async def save_break_preferences(
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_user),
):
    """Save per-user study break reminder preferences."""
    data = await _json_body(request)
    break_enabled = bool(data.get("break_enabled", True))
    break_sound_enabled = bool(data.get("break_sound_enabled", True))

    raw_interval = data.get("break_interval_minutes")
    raw_duration = data.get("break_duration_minutes")

    if isinstance(raw_interval, bool):
        return JSONResponse(
            {"ok": False, "error": "Study interval must be between 5 and 180 minutes."},
            status_code=400,
        )
    try:
        interval_int = int(raw_interval)
    except (TypeError, ValueError):
        return JSONResponse(
            {"ok": False, "error": "Study interval must be between 5 and 180 minutes."},
            status_code=400,
        )
    if not (5 <= interval_int <= 180):
        return JSONResponse(
            {"ok": False, "error": "Study interval must be between 5 and 180 minutes."},
            status_code=400,
        )

    if isinstance(raw_duration, bool):
        return JSONResponse(
            {"ok": False, "error": "Break duration must be between 1 and 30 minutes."},
            status_code=400,
        )
    try:
        duration_int = int(raw_duration)
    except (TypeError, ValueError):
        return JSONResponse(
            {"ok": False, "error": "Break duration must be between 1 and 30 minutes."},
            status_code=400,
        )
    if not (1 <= duration_int <= 30):
        return JSONResponse(
            {"ok": False, "error": "Break duration must be between 1 and 30 minutes."},
            status_code=400,
        )

    try:
        current_user.break_enabled = break_enabled
        current_user.break_interval_minutes = interval_int
        current_user.break_duration_minutes = duration_int
        current_user.break_sound_enabled = break_sound_enabled
        db.commit()
        return JSONResponse(
            {
                "ok": True,
                "breaks": {
                    "enabled": break_enabled,
                    "intervalMinutes": interval_int,
                    "durationMinutes": duration_int,
                    "soundEnabled": break_sound_enabled,
                },
            }
        )
    except Exception:
        db.rollback()
        logger.exception("[settings.save_break_preferences] Failed to save break settings")
        return JSONResponse(
            {
                "ok": False,
                "error": "Could not save break settings right now. Please try again.",
            },
            status_code=500,
        )


@router.post("/update-instance-auth", name="update_instance_auth")
async def update_instance_auth(
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_user),
):
    """Update system-wide account mode and SMTP configuration (admin only)."""
    if not current_user.is_admin:
        return JSONResponse(
            {"status": "error", "message": "Admin privileges required."}, status_code=403
        )

    data = await _json_body(request)
    allow_separate = bool(data.get("allow_separate_accounts"))
    require_email = bool(data.get("require_email_confirmation", True))
    smtp_email = (data.get("smtp_email") or "").strip()
    smtp_app_password = (data.get("smtp_app_password") or "").strip()
    admin_email = (data.get("admin_email") or "").strip().lower()
    admin_password = data.get("admin_password") or ""
    confirm_admin_password = data.get("confirm_admin_password") or ""

    config = SystemConfig.get_config(db)
    was_single_user = not config.allow_separate_accounts

    if was_single_user and allow_separate:
        effective_admin_email = admin_email or (current_user.email or "").strip().lower()
        if effective_admin_email == "local@nvlearn.local" or not _is_valid_email(
            effective_admin_email
        ):
            return JSONResponse(
                {
                    "status": "error",
                    "message": "Please enter a valid login email address for your admin account.",
                },
                status_code=400,
            )
        if effective_admin_email != (current_user.email or "").strip().lower():
            existing = db.scalars(
                select(User).where(
                    User.email == effective_admin_email, User.id != current_user.id
                )
            ).first()
            if existing:
                return JSONResponse(
                    {"status": "error", "message": "That email address is already registered."},
                    status_code=400,
                )
            current_user.email = effective_admin_email

        if len(admin_password) < 6:
            return JSONResponse(
                {
                    "status": "error",
                    "message": "Please set an admin password (at least 6 characters) before enabling separate accounts.",
                },
                status_code=400,
            )
        if admin_password != confirm_admin_password:
            return JSONResponse(
                {"status": "error", "message": "Admin passwords do not match."},
                status_code=400,
            )
        current_user.password = generate_password_hash(
            admin_password, method="pbkdf2:sha256", salt_length=16
        )

    if allow_separate and require_email:
        has_env_smtp = bool(os.getenv("EMAIL") and os.getenv("APP_PASSWORD"))
        effective_email = smtp_email or config.smtp_email or ""
        has_password = bool(smtp_app_password or config.smtp_app_password_encrypted)
        if not (effective_email and has_password) and not has_env_smtp:
            return JSONResponse(
                {
                    "status": "error",
                    "message": "Gmail address and App Password are required when email confirmation is enabled.",
                },
                status_code=400,
            )
        if smtp_email:
            config.smtp_email = smtp_email
        if smtp_app_password:
            config.smtp_app_password_encrypted = encrypt_secret(smtp_app_password)

    try:
        config.allow_separate_accounts = allow_separate
        config.require_email_confirmation = require_email if allow_separate else False
        db.commit()
        return JSONResponse(
            {
                "status": "success",
                "message": "Instance authentication settings saved.",
                "allow_separate_accounts": config.allow_separate_accounts,
                "require_email_confirmation": config.require_email_confirmation,
            }
        )
    except SQLAlchemyError as e:
        db.rollback()
        logger.error("[settings.update_instance_auth] DB error: %s", e)
        return JSONResponse(
            {"status": "error", "message": "Could not save instance settings."},
            status_code=500,
        )
