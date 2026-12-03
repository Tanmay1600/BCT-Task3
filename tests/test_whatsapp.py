"""Tests for WhatsAppService HTTP client error handling and ResponseFormatter."""

import httpx
import pytest

from app.core.config import Settings
from app.schemas.analytics import QueryExecutionResult
from app.schemas.query import SQLGenerationResult
from app.services.response_formatter import ResponseFormatter
from app.services.whatsapp_service import WhatsAppAPIError, WhatsAppService


@pytest.mark.anyio
async def test_send_text_message_success():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == "Bearer test-token-123"
        return httpx.Response(200, json={"messages": [{"id": "wamid.abc"}]})

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        svc = WhatsAppService(
            settings=Settings(ACCESS_TOKEN="test-token-123", PHONE_NUMBER_ID="999"),
            http_client=client,
        )
        res = await svc.send_text_message("919876543210", "Hello analytics")
        assert res["messages"][0]["id"] == "wamid.abc"


@pytest.mark.anyio
async def test_send_text_message_handles_rate_limit_and_failures():
    def rate_limit_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, json={"error": {"message": "Rate limit hit"}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(rate_limit_handler)) as client:
        svc = WhatsAppService(
            settings=Settings(ACCESS_TOKEN="secret-token", PHONE_NUMBER_ID="999"),
            http_client=client,
        )
        with pytest.raises(WhatsAppAPIError, match="rate limit"):
            await svc.send_text_message("919876543210", "Hi")


@pytest.mark.anyio
async def test_send_text_message_missing_credentials():
    svc = WhatsAppService(settings=Settings(ACCESS_TOKEN="", PHONE_NUMBER_ID=""))
    with pytest.raises(WhatsAppAPIError, match="not configured"):
        await svc.send_text_message("919876543210", "Hi")


def test_response_formatter_multi_row_ranking():
    formatter = ResponseFormatter(settings=Settings(CURRENCY="INR"))
    gen = SQLGenerationResult(
        intent="top_campaigns",
        sql_query="SELECT campaign_name, conversions FROM campaigns",
        date_range="Yesterday",
        metric="Conversions",
        explanation="Top 3 Campaigns by Conversions",
    )
    exec_res = QueryExecutionResult(
        columns=["campaign_name", "conversions"],
        rows=[
            {"campaign_name": "Summer Sale", "conversions": 145},
            {"campaign_name": "Lead Generation", "conversions": 112},
            {"campaign_name": "Brand Awareness", "conversions": 87},
        ],
        row_count=3,
    )
    text = formatter.format_result(gen, exec_res)
    assert "Top Campaigns" in text
    assert "1. Summer Sale — 145 conversions" in text
    assert "2. Lead Generation — 112 conversions" in text
    assert "Total Conversions: 344" in text
