"""Symmetric Fernet encryption helpers for saved API keys and SMTP credentials."""

import base64
import hashlib
from typing import Optional

from cryptography.fernet import Fernet, InvalidToken

from ..config import Config
from ..core.context import app_config_var


def _get_fernet() -> Fernet:
    """Derive a deterministic Fernet instance from the active SECRET_KEY."""
    cfg = app_config_var.get() or Config
    secret_key = getattr(cfg, "SECRET_KEY", None) or "dev-fallback-secret-key"
    digest = hashlib.sha256(str(secret_key).encode("utf-8")).digest()
    key = base64.urlsafe_b64encode(digest)
    return Fernet(key)


def encrypt_secret(plaintext: str) -> str:
    """Encrypt a plaintext secret string using Fernet."""
    if not plaintext:
        return ""
    return _get_fernet().encrypt(plaintext.encode("utf-8")).decode("utf-8")


def decrypt_secret(ciphertext: str) -> Optional[str]:
    """Decrypt a Fernet-encrypted secret string, returning None if invalid or empty."""
    if not ciphertext:
        return None
    try:
        return _get_fernet().decrypt(ciphertext.encode("utf-8")).decode("utf-8")
    except (InvalidToken, ValueError, TypeError):
        return None
