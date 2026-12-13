"""Werkzeug-compatible password hashing and verification without Flask/Werkzeug."""

import hashlib
import hmac
import secrets

_SALT_CHARS = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
DEFAULT_PBKDF2_ITERATIONS = 600_000


def generate_password_hash(
    password: str, method: str = "pbkdf2:sha256", salt_length: int = 16
) -> str:
    """Hash password in Werkzeug pbkdf2:sha256:<iterations>$<salt>$<hex> format."""
    parts = method.split(":")
    if parts[0] != "pbkdf2":
        raise ValueError(f"Unsupported password hash method: {method}")
    hash_name = parts[1] if len(parts) > 1 else "sha256"
    iterations = int(parts[2]) if len(parts) > 2 else DEFAULT_PBKDF2_ITERATIONS

    salt = "".join(secrets.choice(_SALT_CHARS) for _ in range(max(1, salt_length)))
    derived = hashlib.pbkdf2_hmac(
        hash_name,
        password.encode("utf-8"),
        salt.encode("utf-8"),
        iterations,
    ).hex()
    return f"pbkdf2:{hash_name}:{iterations}${salt}${derived}"


def check_password_hash(pwhash: str, password: str) -> bool:
    """Verify a password against an existing Werkzeug pbkdf2 or scrypt hash."""
    if not pwhash or not isinstance(pwhash, str):
        return False
    try:
        method, salt, expected_hex = pwhash.split("$", 2)
    except ValueError:
        return False

    parts = method.split(":")
    scheme = parts[0]
    try:
        if scheme == "pbkdf2":
            hash_name = parts[1] if len(parts) > 1 else "sha256"
            iterations = int(parts[2]) if len(parts) > 2 else 260_000
            actual_hex = hashlib.pbkdf2_hmac(
                hash_name,
                password.encode("utf-8"),
                salt.encode("utf-8"),
                iterations,
            ).hex()
            return hmac.compare_digest(actual_hex, expected_hex)

        if scheme == "scrypt" and hasattr(hashlib, "scrypt"):
            n = int(parts[1]) if len(parts) > 1 else 32768
            r = int(parts[2]) if len(parts) > 2 else 8
            p = int(parts[3]) if len(parts) > 3 else 1
            actual_hex = hashlib.scrypt(
                password.encode("utf-8"),
                salt=salt.encode("utf-8"),
                n=n,
                r=r,
                p=p,
                dklen=64,
            ).hex()
            return hmac.compare_digest(actual_hex, expected_hex)
    except (ValueError, TypeError):
        return False

    return False
