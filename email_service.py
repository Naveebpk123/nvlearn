"""
SMTP email integration.

Wraps smtplib for sending verification codes and other transactional
emails. Credentials are resolved dynamically from SystemConfig (with
env var fallback) at send time.
"""

import logging
import os
import smtplib
import threading
from email.message import EmailMessage

logger = logging.getLogger(__name__)

SMTP_SERVER = "smtp.gmail.com"
SMTP_PORT = 587


def get_smtp_credentials() -> tuple[str | None, str | None]:
    """Resolve (smtp_email, smtp_app_password) from SystemConfig or environment variables."""
    from app.core.database import SessionLocal, get_active_db
    from app.models import SystemConfig
    from app.settings.crypto import decrypt_secret

    active_db = get_active_db()
    owns_session = active_db is None
    db = SessionLocal() if owns_session else active_db
    try:
        cfg = SystemConfig.get_config(db)
        if cfg.smtp_email and cfg.smtp_app_password_encrypted:
            decrypted = decrypt_secret(cfg.smtp_app_password_encrypted)
            if decrypted:
                return cfg.smtp_email, decrypted
    except Exception as e:
        logger.warning("[get_smtp_credentials] Could not read SystemConfig: %s", e)
    finally:
        if owns_session:
            db.close()

    return os.getenv("EMAIL"), os.getenv("APP_PASSWORD")


def test_smtp_connection(smtp_email: str, app_password: str) -> tuple[bool, str]:
    """Test SMTP login against smtp.gmail.com:587 and return (ok, message)."""
    if not smtp_email or not app_password:
        return False, "Both Gmail address and App Password are required."
    try:
        with smtplib.SMTP(SMTP_SERVER, SMTP_PORT, timeout=15) as server:
            server.ehlo()
            server.starttls()
            server.ehlo()
            server.login(smtp_email, app_password)
        return True, "SMTP connection verified."
    except Exception as e:
        logger.exception("[test_smtp_connection] SMTP test failed: %s", e)
        return (
            False,
            "SMTP connection test failed. Please check your email address, App Password, and network connection.",
        )


def send_email(
    recipient,
    subject,
    msg_content,
    sender_email: str | None = None,
    sender_password: str | None = None,
):
    """Send an email synchronously. Raises on failure."""
    if not sender_email or not sender_password:
        sender_email, sender_password = get_smtp_credentials()
    if not sender_email or not sender_password:
        raise RuntimeError("SMTP credentials are not configured.")

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = sender_email
    msg["To"] = recipient
    msg.set_content(msg_content)

    try:
        with smtplib.SMTP(SMTP_SERVER, SMTP_PORT) as server:
            server.ehlo()
            server.starttls()
            server.ehlo()
            server.login(sender_email, sender_password)
            server.send_message(msg)
        logger.info(
            "[send_email] Email sent successfully to %s (subject: %s)",
            recipient,
            subject,
        )
        return True
    except Exception as e:
        logger.exception(
            "[send_email] Failed to send email to %s (subject: %s): %s",
            recipient,
            subject,
            e,
        )
        raise


def send_email_threaded(recipient, subject, msg_content):
    """Send an email in a background thread. Returns True if the thread started."""
    sender_email, sender_password = get_smtp_credentials()
    if not sender_email or not sender_password:
        logger.error(
            "[send_email_threaded] Cannot send email to %s: SMTP credentials not configured.",
            recipient,
        )
        return False

    try:
        thread = threading.Thread(
            target=send_email,
            args=(recipient, subject, msg_content, sender_email, sender_password),
            daemon=True,
        )
        thread.start()
        return True
    except Exception as e:
        logger.error(
            "[send_email_threaded] Failed to start email thread for %s: %s",
            recipient,
            e,
        )
        return False
