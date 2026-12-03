"""Official Meta WhatsApp Cloud API integration and webhook message processor."""

from collections import OrderedDict
from contextlib import nullcontext
from typing import Any

import httpx

from app.core.config import Settings, get_settings
from app.core.logging import get_logger
from app.database.connection import get_session_factory
from app.schemas.whatsapp import WebhookPayload, WhatsAppMessage
from app.services.analytics_service import AnalyticsService
from app.utils.date_parser import has_date_expression

logger = get_logger(__name__)

_WHATSAPP_MAX_TEXT_LEN = 4096


class WhatsAppAPIError(RuntimeError):
    """Raised when sending a message via Meta WhatsApp Cloud API fails."""


class MessageDeduplicator:
    """Bounded in-memory LRU set for deduplicating WhatsApp message IDs."""

    def __init__(self, max_size: int = 2000) -> None:
        self.max_size = max_size
        self._seen: OrderedDict[str, None] = OrderedDict()

    def is_duplicate(self, message_id: str) -> bool:
        """Return True if message_id was already processed; otherwise record it."""
        if message_id in self._seen:
            self._seen.move_to_end(message_id)
            return True
        self._seen[message_id] = None
        if len(self._seen) > self.max_size:
            self._seen.popitem(last=False)
        return False


class WhatsAppService:
    """Handles incoming Meta webhook events and outbound WhatsApp messages."""

    def __init__(
        self,
        analytics_service: AnalyticsService | None = None,
        settings: Settings | None = None,
        http_client: httpx.AsyncClient | None = None,
        deduplicator: MessageDeduplicator | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.analytics_service = analytics_service or AnalyticsService(settings=self.settings)
        self._http_client = http_client
        self.deduplicator = deduplicator or MessageDeduplicator()
        self._pending_clarifications: dict[str, str] = {}
        self._last_questions: dict[str, str] = {}

    @property
    def messages_url(self) -> str:
        """Construct the Meta Graph API messages endpoint URL."""
        return (
            f"https://graph.facebook.com/{self.settings.meta_api_version}/"
            f"{self.settings.meta_phone_number_id}/messages"
        )

    async def send_text_message(self, recipient: str, text_body: str) -> dict[str, Any]:
        """Send a text message through the official Meta WhatsApp Cloud API."""
        if not self.settings.is_meta_configured:
            raise WhatsAppAPIError(
                "Meta WhatsApp credentials (ACCESS_TOKEN / PHONE_NUMBER_ID) are not configured."
            )

        truncated_body = text_body[:_WHATSAPP_MAX_TEXT_LEN]
        payload = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": recipient,
            "type": "text",
            "text": {
                "preview_url": False,
                "body": truncated_body,
            },
        }
        headers = {
            "Authorization": f"Bearer {self.settings.meta_access_token}",
            "Content-Type": "application/json",
        }

        try:
            if self._http_client is not None:
                response = await self._http_client.post(
                    self.messages_url,
                    json=payload,
                    headers=headers,
                    timeout=15.0,
                )
            else:
                async with httpx.AsyncClient(timeout=15.0) as client:
                    response = await client.post(
                        self.messages_url,
                        json=payload,
                        headers=headers,
                    )
        except httpx.TimeoutException as exc:
            logger.error("Meta WhatsApp API request timed out.")
            raise WhatsAppAPIError("Meta WhatsApp API request timed out.") from exc
        except httpx.HTTPError as exc:
            logger.error("Meta WhatsApp API transport error: %s", exc)
            raise WhatsAppAPIError(f"Meta WhatsApp API transport error: {exc}") from exc

        if response.status_code == 429:
            logger.warning("Meta WhatsApp API rate limit hit (HTTP 429).")
            raise WhatsAppAPIError("Meta WhatsApp API rate limit exceeded.")

        if response.status_code >= 400:
            logger.error(
                "Meta WhatsApp API returned HTTP %d: %s",
                response.status_code,
                response.text[:300],
            )
            raise WhatsAppAPIError(
                f"Meta WhatsApp API error (HTTP {response.status_code})."
            )

        return response.json()

    @staticmethod
    def extract_messages(payload: WebhookPayload) -> list[WhatsAppMessage]:
        """Extract incoming user messages from a Meta webhook payload."""
        if payload.object != "whatsapp_business_account":
            return []

        messages: list[WhatsAppMessage] = []
        for entry in payload.entry:
            for change in entry.changes:
                if change.field != "messages":
                    continue
                messages.extend(change.value.messages)
        return messages

    async def process_webhook_payload(self, payload: WebhookPayload) -> dict[str, Any]:
        """
        Process all messages in a Meta webhook event.

        Status updates and duplicate message deliveries are acknowledged safely
        without triggering duplicate replies.
        """
        messages = self.extract_messages(payload)
        if not messages:
            return {"processed": 0, "skipped": 0, "errors": 0}

        processed = 0
        skipped = 0
        errors = 0

        for msg in messages:
            if self.deduplicator.is_duplicate(msg.id):
                logger.info("Skipping duplicate WhatsApp message id=%s", msg.id)
                skipped += 1
                continue

            if msg.type != "text" or msg.text is None or not msg.text.body.strip():
                reply_text = (
                    "I currently support text questions about your marketing analytics "
                    "(e.g. 'What is today's total spend?' or 'Which campaign has the highest ROAS?')."
                )
            else:
                user_text = msg.text.body.strip()
                lower_text = user_text.lower()
                is_new_full_question = any(
                    kw in lower_text
                    for kw in (
                        "what is",
                        "what's",
                        "which ",
                        "show me",
                        "compare ",
                        "how much",
                        "how many",
                        "total spend",
                        "give me",
                        "list ",
                    )
                )
                has_metric_keyword = any(
                    kw in lower_text
                    for kw in (
                        "spend",
                        "cpc",
                        "cpa",
                        "ctr",
                        "roas",
                        "clicks",
                        "impressions",
                        "conversions",
                        "purchase",
                        "lead",
                        "revenue",
                        "reach",
                        "cart",
                    )
                )
                is_standalone_time_query = has_metric_keyword and has_date_expression(user_text)

                effective_question = user_text
                if (
                    msg.from_ in self._pending_clarifications
                    and not is_new_full_question
                    and not is_standalone_time_query
                ):
                    original_q = self._pending_clarifications.pop(msg.from_)
                    effective_question = f"{original_q} (User clarified: {user_text})"
                elif (
                    not is_new_full_question
                    and not is_standalone_time_query
                    and not has_metric_keyword
                    and len(user_text.split()) <= 6
                    and msg.from_ in self._last_questions
                ):
                    prev_q = self._last_questions[msg.from_]
                    effective_question = f"{user_text} (Context from previous query: {prev_q})"
                else:
                    self._pending_clarifications.pop(msg.from_, None)

                session_ctx = (
                    get_session_factory()()
                    if self.settings.is_database_configured
                    else nullcontext(None)
                )
                with session_ctx as db_session:
                    query_response = self.analytics_service.answer_question(
                        effective_question,
                        metadata_session=db_session,
                    )

                if query_response.clarification_required:
                    self._pending_clarifications[msg.from_] = effective_question
                else:
                    self._last_questions[msg.from_] = user_text
                reply_text = query_response.answer

            try:
                await self.send_text_message(recipient=msg.from_, text_body=reply_text)
                processed += 1
            except WhatsAppAPIError as exc:
                logger.error("Failed to deliver WhatsApp reply for msg id=%s: %s", msg.id, exc)
                errors += 1

        return {"processed": processed, "skipped": skipped, "errors": errors}
