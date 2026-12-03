"""Tests for GET /webhook and POST /webhook endpoints."""

import hashlib
import hmac
import json

from fastapi.testclient import TestClient

from app.api.routes.webhook import get_whatsapp_service
from app.core.config import Settings
from app.main import create_app
from app.schemas.query import QueryResponse
from app.services.whatsapp_service import MessageDeduplicator, WhatsAppService


def test_webhook_verification_success_and_failure(monkeypatch):
    monkeypatch.setattr(
        "app.api.routes.webhook.get_settings",
        lambda: Settings(VERIFY_TOKEN="my-secret-verify-token"),
    )
    client = TestClient(create_app())

    ok = client.get(
        "/webhook",
        params={
            "hub.mode": "subscribe",
            "hub.verify_token": "my-secret-verify-token",
            "hub.challenge": "123456789",
        },
    )
    assert ok.status_code == 200
    assert ok.text == "123456789"

    bad = client.get(
        "/webhook",
        params={
            "hub.mode": "subscribe",
            "hub.verify_token": "wrong-token",
            "hub.challenge": "123456789",
        },
    )
    assert bad.status_code == 403


def _sample_text_webhook(msg_id: str = "wamid.123", msg_type: str = "text", body: str = "What is today's spend?"):
    msg: dict = {
        "from": "919876543210",
        "id": msg_id,
        "timestamp": "1733214000",
        "type": msg_type,
    }
    if msg_type == "text":
        msg["text"] = {"body": body}

    return {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": "1119909931078684",
                "changes": [
                    {
                        "field": "messages",
                        "value": {
                            "messaging_product": "whatsapp",
                            "messages": [msg],
                        },
                    }
                ],
            }
        ],
    }


def test_webhook_processes_text_deduplicates_and_handles_unsupported(monkeypatch):
    sent_messages: list[tuple[str, str]] = []

    class FakeAnalytics:
        def answer_question(self, question: str, **_kwargs):
            return QueryResponse(success=True, answer=f"Answer for: {question}")

    svc = WhatsAppService(
        analytics_service=FakeAnalytics(),  # type: ignore[arg-type]
        settings=Settings(ACCESS_TOKEN="tok", PHONE_NUMBER_ID="123", APP_SECRET=""),
        deduplicator=MessageDeduplicator(max_size=100),
    )

    async def fake_send(recipient: str, text_body: str):
        sent_messages.append((recipient, text_body))
        return {"messages": [{"id": "wamid.out"}]}

    monkeypatch.setattr(svc, "send_text_message", fake_send)
    monkeypatch.setattr("app.api.routes.webhook.get_settings", lambda: svc.settings)

    app = create_app()
    app.dependency_overrides[get_whatsapp_service] = lambda: svc
    client = TestClient(app)

    # 1. Text message
    r1 = client.post("/webhook", json=_sample_text_webhook(msg_id="wamid.1"))
    assert r1.status_code == 200
    assert r1.json()["processed"] == 1
    assert len(sent_messages) == 1

    # 2. Duplicate delivery of wamid.1 must be skipped
    r2 = client.post("/webhook", json=_sample_text_webhook(msg_id="wamid.1"))
    assert r2.status_code == 200
    assert r2.json()["skipped"] == 1
    assert len(sent_messages) == 1

    # 3. Unsupported message type (image)
    r3 = client.post("/webhook", json=_sample_text_webhook(msg_id="wamid.2", msg_type="image"))
    assert r3.status_code == 200
    assert r3.json()["processed"] == 1
    assert "support text questions" in sent_messages[-1][1].lower()

    # 4. Status-only update (no user message)
    status_payload = {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": "1119909931078684",
                "changes": [
                    {
                        "field": "messages",
                        "value": {
                            "messaging_product": "whatsapp",
                            "statuses": [{"id": "wamid.out", "status": "delivered"}],
                        },
                    }
                ],
            }
        ],
    }
    r4 = client.post("/webhook", json=status_payload)
    assert r4.status_code == 200
    assert r4.json()["processed"] == 0
    assert len(sent_messages) == 2


def test_webhook_rejects_invalid_signature(monkeypatch):
    settings = Settings(APP_SECRET="supersecret", ACCESS_TOKEN="tok", PHONE_NUMBER_ID="123")
    monkeypatch.setattr("app.api.routes.webhook.get_settings", lambda: settings)

    app = create_app()
    client = TestClient(app)

    payload_bytes = json.dumps(_sample_text_webhook()).encode("utf-8")
    resp = client.post(
        "/webhook",
        content=payload_bytes,
        headers={
            "Content-Type": "application/json",
            "X-Hub-Signature-256": "sha256=deadbeef",
        },
    )
    assert resp.status_code == 403

    valid_sig = "sha256=" + hmac.new(b"supersecret", payload_bytes, hashlib.sha256).hexdigest()
    # With valid sig it passes signature check (200)
    svc = WhatsAppService(settings=settings)

    async def fake_send(recipient: str, text_body: str):
        return {"ok": True}

    svc.analytics_service.answer_question = lambda q, **kw: QueryResponse(success=True, answer="ok")  # type: ignore[method-assign]
    svc.send_text_message = fake_send  # type: ignore[method-assign]
    app.dependency_overrides[get_whatsapp_service] = lambda: svc

    ok_resp = client.post(
        "/webhook",
        content=payload_bytes,
        headers={"Content-Type": "application/json", "X-Hub-Signature-256": valid_sig},
    )
    assert ok_resp.status_code == 200


def test_webhook_preserves_pending_clarification_on_date_reply(monkeypatch):
    received_questions: list[str] = []

    class FakeAnalytics:
        def answer_question(self, question: str, **_kwargs):
            received_questions.append(question)
            if len(received_questions) == 1:
                return QueryResponse(
                    success=True,
                    answer="Which date range would you like?",
                    clarification_required=True,
                )
            return QueryResponse(success=True, answer="Top Campaigns\n1. Campaign A — 10 purchases")

    svc = WhatsAppService(
        analytics_service=FakeAnalytics(),  # type: ignore[arg-type]
        settings=Settings(ACCESS_TOKEN="tok", PHONE_NUMBER_ID="123", APP_SECRET=""),
        deduplicator=MessageDeduplicator(max_size=100),
    )

    async def fake_send(recipient: str, text_body: str):
        return {"messages": [{"id": "wamid.out"}]}

    monkeypatch.setattr(svc, "send_text_message", fake_send)
    monkeypatch.setattr("app.api.routes.webhook.get_settings", lambda: svc.settings)

    app = create_app()
    app.dependency_overrides[get_whatsapp_service] = lambda: svc
    client = TestClient(app)

    client.post("/webhook", json=_sample_text_webhook(msg_id="wamid.c1", body="Top campaigns by purchase"))
    client.post("/webhook", json=_sample_text_webhook(msg_id="wamid.c2", body="This week"))

    assert len(received_questions) == 2
    assert "Top campaigns by purchase" in received_questions[1]
    assert "This week" in received_questions[1]
