"""Tests for metrics, date parsing, SafeQueryExecutor, AnalyticsService, and /api/query."""

import json
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.api.routes.query import _optional_db, get_analytics_service
from app.core.config import Settings
from app.main import create_app
from app.services.analytics_service import AnalyticsService
from app.services.data_source_service import DataSourceService
from app.services.groq_service import GroqService
from app.services.nl_to_sql import NLToSQLService
from app.services.query_executor import SafeQueryExecutor
from app.utils.date_parser import resolve_date_range
from app.utils.metric_calculator import calculate_metrics


def test_metric_calculator_and_zero_denominators():
    m = calculate_metrics(
        total_spend=1000,
        total_impressions=50000,
        total_clicks=1000,
        total_conversions=50,
        total_revenue=4500,
    )
    assert m.cpc == Decimal("1.00")
    assert m.cpa == Decimal("20.00")
    assert m.ctr_pct == Decimal("2.00")
    assert m.conversion_rate_pct == Decimal("5.00")
    assert m.roas == Decimal("4.50")

    zero = calculate_metrics(0, 0, 0, 0, 0)
    assert zero.cpc is None
    assert zero.cpa is None
    assert zero.ctr_pct is None
    assert zero.conversion_rate_pct is None
    assert zero.roas is None


def test_date_range_resolution_and_ambiguity():
    ref = date(2026, 12, 3)  # Thursday
    assert resolve_date_range("today", today=ref).start_date == date(2026, 12, 3)
    assert resolve_date_range("yesterday", today=ref).start_date == date(2026, 12, 2)

    this_week = resolve_date_range("this week", today=ref)
    assert (this_week.start_date, this_week.end_date) == (date(2026, 11, 30), date(2026, 12, 3))

    last_week = resolve_date_range("last week", today=ref)
    assert (last_week.start_date, last_week.end_date) == (date(2026, 11, 23), date(2026, 11, 29))

    last_7 = resolve_date_range("last 7 days", today=ref)
    assert (last_7.start_date, last_7.end_date) == (date(2026, 11, 27), date(2026, 12, 3))

    last_30 = resolve_date_range("last 30 days", today=ref)
    assert (last_30.start_date, last_30.end_date) == (date(2026, 11, 4), date(2026, 12, 3))

    last_month = resolve_date_range("last month", today=ref)
    assert (last_month.start_date, last_month.end_date) == (date(2026, 11, 1), date(2026, 11, 30))

    july_2026 = resolve_date_range("How much in July 2026?", today=ref)
    assert july_2026.ambiguous is False
    assert (july_2026.start_date, july_2026.end_date) == (date(2026, 7, 1), date(2026, 7, 31))

    july_ambig = resolve_date_range("How much in July?", today=ref)
    assert july_ambig.ambiguous is True
    assert "year" in (july_ambig.clarification_message or "").lower()


def _make_analytics_service(db_session_factory, groq_payload: dict) -> AnalyticsService:
    class MockCompletions:
        def create(self, **kwargs):
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(content=json.dumps(groq_payload))
                    )
                ]
            )

    settings = Settings(
        GROQ_API_KEY="gsk_test",
        CURRENCY="INR",
        APP_TIMEZONE="Asia/Kolkata",
        ACTIVE_DATA_SOURCE="SYNTHETIC",
    )
    mock_client = SimpleNamespace(chat=SimpleNamespace(completions=MockCompletions()))
    groq_svc = GroqService(settings=settings, client=mock_client)
    nl_svc = NLToSQLService(groq_service=groq_svc, settings=settings)
    executor = SafeQueryExecutor(settings=settings, session_factory=db_session_factory)
    ds_svc = DataSourceService(settings=settings)
    return AnalyticsService(
        nl_to_sql=nl_svc,
        executor=executor,
        settings=settings,
        data_source_service=ds_svc,
    )


def test_end_to_end_today_spend_and_platform_comparison(db_session_factory):
    # 1. Today's spend
    svc = _make_analytics_service(
        db_session_factory,
        {
            "intent": "total_spend",
            "sql_query": (
                "SELECT COALESCE(SUM(amount_spent), 0) AS total_spend, "
                "COUNT(DISTINCT campaign_id) AS active_campaigns, "
                "COALESCE(SUM(clicks), 0) AS total_clicks, "
                "COALESCE(SUM(conversions), 0) AS conversions "
                "FROM daily_spends WHERE data_source = :data_source AND spend_date = :spend_date"
            ),
            "query_parameters": {"data_source": "SYNTHETIC", "spend_date": "2026-12-03"},
            "date_range": "03 December 2026",
            "metric": "Total Spend",
            "explanation": "Marketing Spend Report",
            "clarification_required": False,
        },
    )
    resp = svc.answer_question("What is today's total spend?", reference_date=date(2026, 12, 3))
    assert resp.success is True
    assert resp.row_count == 1
    assert "₹" in resp.answer
    assert resp.rows[0]["total_spend"] > 0

    # 2. Platform comparison
    cmp_svc = _make_analytics_service(
        db_session_factory,
        {
            "intent": "platform_comparison",
            "sql_query": (
                "SELECT p.platform_name, SUM(ds.amount_spent) AS total_spend "
                "FROM daily_spends ds "
                "JOIN campaigns c ON c.campaign_id = ds.campaign_id "
                "JOIN platforms p ON p.platform_id = c.platform_id "
                "WHERE ds.data_source = :data_source "
                "AND p.platform_name IN ('Meta', 'Google') "
                "AND ds.spend_date BETWEEN :start_date AND :end_date "
                "GROUP BY p.platform_name ORDER BY total_spend DESC"
            ),
            "query_parameters": {"data_source": "SYNTHETIC", "start_date": "2026-11-27", "end_date": "2026-12-03"},
            "date_range": "Last 7 Days",
            "metric": "Total Spend",
            "explanation": "Platform Spend Comparison",
            "clarification_required": False,
        },
    )
    cmp_resp = cmp_svc.answer_question("Compare spend between Meta and Google for the last 7 days")
    assert cmp_resp.success is True
    assert cmp_resp.row_count == 2
    assert "more than" in cmp_resp.answer


def test_empty_results_and_unsafe_sql_rejection(db_session_factory):
    empty_svc = _make_analytics_service(
        db_session_factory,
        {
            "intent": "campaign_cpc",
            "sql_query": "SELECT campaign_name FROM campaigns WHERE data_source = :data_source AND campaign_name = :name",
            "query_parameters": {"data_source": "SYNTHETIC", "name": "NonExistent Campaign XYZ"},
            "date_range": "All Time",
            "metric": "CPC",
            "explanation": "Campaign CPC",
            "clarification_required": False,
        },
    )
    empty_resp = empty_svc.answer_question("What is the CPC for NonExistent Campaign XYZ?")
    assert empty_resp.success is True
    assert empty_resp.row_count == 0
    assert "No matching campaign or marketing data" in empty_resp.answer

    unsafe_svc = _make_analytics_service(
        db_session_factory,
        {
            "intent": "malicious",
            "sql_query": "DROP TABLE campaigns",
            "query_parameters": {},
            "explanation": "Drop",
            "clarification_required": False,
        },
    )
    unsafe_resp = unsafe_svc.answer_question("Drop all tables")
    assert unsafe_resp.success is False
    assert "validation failed" in (unsafe_resp.error or "").lower()


def test_internal_query_api_endpoint(db_session_factory):
    svc = _make_analytics_service(
        db_session_factory,
        {
            "intent": "zero_conversions",
            "sql_query": (
                "SELECT c.campaign_name, SUM(ds.amount_spent) AS total_spend "
                "FROM campaigns c JOIN daily_spends ds ON ds.campaign_id = c.campaign_id "
                "WHERE ds.data_source = :data_source "
                "GROUP BY c.campaign_name HAVING SUM(ds.conversions) = 0 "
                "ORDER BY total_spend DESC"
            ),
            "query_parameters": {"data_source": "SYNTHETIC"},
            "date_range": "All Time",
            "metric": "Conversions",
            "explanation": "Campaigns with Zero Conversions",
            "clarification_required": False,
        },
    )
    app = create_app()
    app.dependency_overrides[get_analytics_service] = lambda: svc
    app.dependency_overrides[_optional_db] = lambda: None
    client = TestClient(app)
    resp = client.post("/api/query", json={"question": "Which campaigns have zero conversions?"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["success"] is True
    assert body["row_count"] >= 1
    assert "Brand Awareness" in body["answer"]
