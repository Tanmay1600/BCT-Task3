"""Security helpers for webhook verification and signature validation."""

import hashlib
import hmac

from fastapi import Header, HTTPException, status

from app.core.config import get_settings


def verify_webhook_token(
    mode: str | None,
    token: str | None,
    expected_token: str,
) -> bool:
    """Verify Meta webhook subscription challenge parameters."""
    if mode != "subscribe" or not token or not expected_token:
        return False
    return hmac.compare_digest(token, expected_token)


def verify_meta_signature(
    payload_bytes: bytes,
    signature_header: str | None,
    app_secret: str,
) -> bool:
    """Verify X-Hub-Signature-256 header from Meta webhooks when app_secret is set."""
    if not app_secret or not signature_header:
        return False
    if not signature_header.startswith("sha256="):
        return False
    provided_sig = signature_header.split("sha256=", 1)[1].strip()
    expected_sig = hmac.new(
        app_secret.encode("utf-8"),
        payload_bytes,
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(provided_sig, expected_sig)


def require_admin_key(
    x_admin_key: str | None = Header(default=None, alias="X-Admin-Key"),
) -> None:
    """Protect sync and data-source endpoints with X-Admin-Key when ADMIN_API_KEY is set."""
    settings = get_settings()
    if not settings.admin_api_key.strip():
        return
    if not x_admin_key or not hmac.compare_digest(x_admin_key, settings.admin_api_key):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing X-Admin-Key header.",
        )
