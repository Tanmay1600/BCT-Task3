"""Tests for Groq structured JSON parsing and NLToSQLService."""

import json
from datetime import date
from types import SimpleNamespace

import pytest

from app.core.config import Settings
from app.services.groq_service import GroqService, GroqServiceError
from app.services.nl_to_sql import NLToSQLService


def _fake_groq_response(content: str):
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=content))]
    )


def test_parse_valid_structured_json():
    payload = {
        "intent": "total_spend",
        "sql_query": "SELECT SUM(amount_spent) AS total_spend FROM daily_spends WHERE spend_date = :d",
        "query_parameters": {"d": "2026-12-03"},
        "date_range": "Today",
        "metric": "Total Spend",
        "explanation": "Total Spend Today",
        "clarification_required": False,
        "clarification_question": None,
    }
    res = GroqService.parse_structured_response(json.dumps(payload))
    assert res.intent == "total_spend"
    assert res.query_parameters["d"] == "2026-12-03"
    assert res.clarification_required is False


def test_parse_markdown_fenced_json():
    raw = '```json\n{"intent": "clarification", "sql_query": null, "clarification_required": true, "clarification_question": "Which year?"}\n```'
    res = GroqService.parse_structured_response(raw)
    assert res.clarification_required is True
    assert res.clarification_question == "Which year?"


def test_parse_invalid_json_raises_error():
    with pytest.raises(GroqServiceError, match="invalid JSON"):
        GroqService.parse_structured_response("not valid json {")


def test_parse_missing_required_fields_raises_error():
    with pytest.raises(GroqServiceError, match="schema validation"):
        GroqService.parse_structured_response('{"sql_query": "SELECT 1"}')


def test_nl_to_sql_builds_prompt_and_calls_mocked_groq(db_session_factory):
    captured = {}

    class MockCompletions:
        def create(self, **kwargs):
            captured.update(kwargs)
            return _fake_groq_response(
                json.dumps(
                    {
                        "intent": "zero_conversions",
                        "sql_query": "SELECT c.campaign_name FROM campaigns c JOIN daily_spends ds ON ds.campaign_id = c.campaign_id GROUP BY c.campaign_name HAVING SUM(ds.conversions) = 0",
                        "query_parameters": {},
                        "date_range": "All Time",
                        "metric": "Conversions",
                        "explanation": "Campaigns with zero conversions",
                        "clarification_required": False,
                    }
                )
            )

    mock_client = SimpleNamespace(chat=SimpleNamespace(completions=MockCompletions()))
    settings = Settings(GROQ_API_KEY="gsk_test_key", GROQ_MODEL="llama-3.3-70b-versatile")
    groq_svc = GroqService(settings=settings, client=mock_client)
    nl_svc = NLToSQLService(groq_service=groq_svc, settings=settings)

    with db_session_factory() as session:
        res = nl_svc.convert(
            "Which campaigns have zero conversions?",
            session=session,
            reference_date=date(2026, 12, 3),
        )

    assert res.intent == "zero_conversions"
    sys_msg = captured["messages"][0]["content"]
    assert "Summer Sale" in sys_msg
    assert "2026-12-03" in sys_msg
    assert "Asia/Kolkata" in sys_msg
