"""Meta WhatsApp Cloud API webhook verification and event ingestion endpoints."""

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response, status

from app.core.config import get_settings
from app.core.logging import get_logger
from app.core.security import verify_meta_signature, verify_webhook_token
from app.schemas.whatsapp import WebhookPayload
from app.services.whatsapp_service import WhatsAppService

logger = get_logger(__name__)

router = APIRouter(tags=["WhatsApp Webhook"])

_whatsapp_service_singleton: WhatsAppService | None = None


def get_whatsapp_service() -> WhatsAppService:
    """Return shared WhatsAppService instance so deduplication persists across requests."""
    global _whatsapp_service_singleton
    if _whatsapp_service_singleton is None:
        _whatsapp_service_singleton = WhatsAppService()
    return _whatsapp_service_singleton


@router.get("/webhook")
def verify_webhook(
    hub_mode: str | None = Query(default=None, alias="hub.mode"),
    hub_verify_token: str | None = Query(default=None, alias="hub.verify_token"),
    hub_challenge: str | None = Query(default=None, alias="hub.challenge"),
) -> Response:
    """Verify Meta webhook subscription challenge."""
    settings = get_settings()
    if verify_webhook_token(hub_mode, hub_verify_token, settings.meta_verify_token):
        logger.info("Meta webhook verification succeeded.")
        return Response(content=hub_challenge or "", media_type="text/plain")

    logger.warning("Meta webhook verification failed.")
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Webhook verification failed.",
    )


@router.post("/webhook")
async def receive_webhook(
    request: Request,
    x_hub_signature_256: str | None = Header(default=None, alias="X-Hub-Signature-256"),
    service: WhatsAppService = Depends(get_whatsapp_service),
) -> dict[str, object]:
    """Receive incoming Meta WhatsApp webhook events and send responses."""
    settings = get_settings()
    raw_body = await request.body()

    # Validate signature if provided (or enforced when APP_SECRET is set and header is present)
    if x_hub_signature_256 is not None and settings.meta_app_secret:
        if not verify_meta_signature(raw_body, x_hub_signature_256, settings.meta_app_secret):
            logger.warning("Invalid X-Hub-Signature-256 on incoming webhook.")
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Invalid webhook signature.",
            )

    try:
        payload = WebhookPayload.model_validate_json(raw_body)
    except Exception as exc:
        logger.warning("Malformed webhook payload: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid webhook payload.",
        ) from exc

    summary = await service.process_webhook_payload(payload)
    return {"status": "received", **summary}
