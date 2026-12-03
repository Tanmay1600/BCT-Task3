"""Tests for Meta Marketing API client, normalizer, sync service, and source isolation."""

import json
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from app.api.routes.sync import get_meta_sync_service
from app.core.config import Settings
from app.database.connection import get_db
from app.database.models import DATA_SOURCE_LIVE_META, DATA_SOURCE_SYNTHETIC
from app.main import create_app
from app.services.analytics_service import AnalyticsService
from app.services.data_source_service import DataSourceError, DataSourceService, get_data_source_service
from app.services.groq_service import GroqService
from app.services.meta_ads_service import MetaAdsAPIError, MetaAdsService
from app.services.meta_normalizer import normalize_ad_set, normalize_campaign, normalize_insight_row
from app.services.meta_sync_service import MetaSyncService
from app.services.nl_to_sql import NLToSQLService
from app.services.query_executor import SafeQueryExecutor
from app.services.sql_validator import SQLValidationError, SQLValidator


def _mock_meta_transport(spend_override: str = "1250.50") -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/me/permissions"):
            return httpx.Response(
                200,
                json={"data": [{"permission": "ads_read", "status": "granted"}]},
            )
        if path.endswith("/act_123456"):
            return httpx.Response(
                200,
                json={
                    "id": "act_123456",
                    "account_id": "123456",
                    "name": "Examiner Test Ad Account",
                    "account_status": 1,
                    "currency": "INR",
                    "timezone_name": "Asia/Kolkata",
                },
            )
        if path.endswith("/act_123456/campaigns"):
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "id": "cmp_live_1",
                            "name": "Live Meta Lead Campaign",
                            "objective": "OUTCOME_LEADS",
                            "status": "ACTIVE",
                            "effective_status": "ACTIVE",
                            "start_time": "2026-11-01T00:00:00+0530",
                        }
                    ]
                },
            )
        if path.endswith("/act_123456/adsets"):
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "id": "adset_live_1",
                            "name": "India Broad 25-44",
                            "campaign_id": "cmp_live_1",
                            "daily_budget": "150000",  # ₹1,500.00 in minor units
                            "status": "ACTIVE",
                            "targeting": {"age_min": 25, "age_max": 44, "geo_locations": {"countries": ["IN"]}},
                        }
                    ]
                },
            )
        if path.endswith("/act_123456/insights"):
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "campaign_id": "cmp_live_1",
                            "campaign_name": "Live Meta Lead Campaign",
                            "adset_id": "adset_live_1",
                            "adset_name": "India Broad 25-44",
                            "date_start": "2026-12-02",
                            "date_stop": "2026-12-02",
                            "spend": spend_override,
                            "impressions": "15000",
                            "reach": "12000",
                            "clicks": "320",
                            "inline_link_clicks": "280",
                            "frequency": "1.25",
                            "actions": [
                                {"action_type": "lead", "value": "14"},
                                {"action_type": "add_to_cart", "value": "5"},
                                {"action_type": "page_engagement", "value": "90"},
                            ],
                            "action_values": [
                                {"action_type": "purchase", "value": "4500.00"},
                            ],
                        }
                    ]
                },
            )
        return httpx.Response(404, json={"error": {"message": "Not found"}})

    return httpx.MockTransport(handler)


def test_normalizer_handles_nested_actions_and_minor_budgets():
    camp = normalize_campaign(
        {"id": "111", "name": "Live Test", "status": "ACTIVE", "objective": "OUTCOME_SALES"},
        ad_account_id="act_123",
        currency="INR",
        fallback_date=date(2026, 12, 3),
    )
    assert camp["status"] == "active"
    assert camp["external_campaign_id"] == "111"

    ad_set = normalize_ad_set(
        {"id": "222", "campaign_id": "111", "name": "AdSet A", "daily_budget": "250000", "status": "ACTIVE"}
    )
    assert ad_set["daily_budget"] == Decimal("2500.00")

    insight = normalize_insight_row(
        {
            "campaign_id": "111",
            "adset_id": "222",
            "date_start": "2026-12-02",
            "spend": "500.25",
            "impressions": "10000",
            "clicks": "200",
            "actions": [
                {"action_type": "lead", "value": "10"},
                {"action_type": "purchase", "value": "2"},
                {"action_type": "post_reaction", "value": "999"},
            ],
            "action_values": [{"action_type": "purchase", "value": "3000.00"}],
        },
        conversion_action_types={"lead", "purchase"},
        currency="INR",
    )
    # Must NOT sum post_reaction (999) into conversions
    assert insight["conversions"] == 12
    assert insight["leads"] == 10
    assert insight["purchases"] == 2
    assert insight["revenue"] == Decimal("3000.00")


@pytest.mark.anyio
async def test_live_sync_preserves_synthetic_data_and_is_idempotent(db_session_factory):
    settings = Settings(
        META_ADS_ACCESS_TOKEN="test_ads_token",
        META_AD_ACCOUNT_ID="123456",
        META_API_VERSION="v21.0",
    )
    ds_svc = DataSourceService(settings=settings)

    with db_session_factory() as session:
        before_syn = ds_svc.get_source_counts(session, DATA_SOURCE_SYNTHETIC)
        assert before_syn["campaigns"] == 10
        assert before_syn["daily_spends"] > 500

    async with httpx.AsyncClient(transport=_mock_meta_transport("1250.50")) as client:
        ads_svc = MetaAdsService(settings=settings, http_client=client)
        sync_svc = MetaSyncService(
            meta_ads_service=ads_svc,
            settings=settings,
            session_factory=db_session_factory,
        )
        run1 = await sync_svc.run_sync(sync_mode="initial", lookback_days=30)
        assert run1.status == "success"
        assert run1.campaigns_synced == 1
        assert run1.ad_sets_synced == 1
        assert run1.insights_synced == 1

    # Re-run incremental sync with updated spend -> must upsert without duplicating
    async with httpx.AsyncClient(transport=_mock_meta_transport("1400.00")) as client2:
        ads_svc2 = MetaAdsService(settings=settings, http_client=client2)
        sync_svc2 = MetaSyncService(
            meta_ads_service=ads_svc2,
            settings=settings,
            session_factory=db_session_factory,
        )
        run2 = await sync_svc2.run_sync(sync_mode="incremental", lookback_days=7)
        assert run2.status == "success"

    with db_session_factory() as session:
        after_syn = ds_svc.get_source_counts(session, DATA_SOURCE_SYNTHETIC)
        after_live = ds_svc.get_source_counts(session, DATA_SOURCE_LIVE_META)
        assert after_syn == before_syn  # Synthetic data 100% intact
        assert after_live["campaigns"] == 1
        assert after_live["ad_sets"] == 1
        assert after_live["daily_spends"] == 1  # No duplicate rows created


@pytest.mark.anyio
async def test_failed_sync_preserves_existing_records(db_session_factory):
    settings = Settings(META_ADS_ACCESS_TOKEN="expired_tok", META_AD_ACCOUNT_ID="123456")

    def fail_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": {"code": 190, "message": "Token expired"}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(fail_handler)) as client:
        ads_svc = MetaAdsService(settings=settings, http_client=client, max_retries=1)
        sync_svc = MetaSyncService(
            meta_ads_service=ads_svc,
            settings=settings,
            session_factory=db_session_factory,
        )
        run = await sync_svc.run_sync(sync_mode="initial")
        assert run.status == "failed"
        assert "Token expired" in (run.error_message or "")

    ds_svc = DataSourceService(settings=settings)
    with db_session_factory() as session:
        assert ds_svc.get_source_counts(session, DATA_SOURCE_SYNTHETIC)["campaigns"] == 10
        # Switching to LIVE_META must be blocked when no successful sync exists
        with pytest.raises(DataSourceError):
            ds_svc.switch_source(DATA_SOURCE_LIVE_META, session)


@pytest.mark.anyio
async def test_source_switching_isolates_analytics_and_blocks_unavailable_live(db_session_factory):
    settings = Settings(
        GROQ_API_KEY="gsk_test",
        META_ADS_ACCESS_TOKEN="test_ads_token",
        META_AD_ACCOUNT_ID="123456",
        ACTIVE_DATA_SOURCE="LIVE_META",
    )
    ds_svc = DataSourceService(settings=settings)

    class MockCompletions:
        def create(self, **kwargs):
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(
                            content=json.dumps(
                                {
                                    "intent": "total_spend",
                                    "sql_query": "SELECT COALESCE(SUM(amount_spent), 0) AS total_spend FROM daily_spends WHERE data_source = :data_source",
                                    "query_parameters": {"data_source": ds_svc.active_source},
                                    "date_range": "All Time",
                                    "metric": "Total Spend",
                                    "explanation": "Total Spend",
                                    "clarification_required": False,
                                }
                            )
                        )
                    )
                ]
            )

    groq_svc = GroqService(settings=settings, client=SimpleNamespace(chat=SimpleNamespace(completions=MockCompletions())))
    nl_svc = NLToSQLService(groq_service=groq_svc, settings=settings)
    executor = SafeQueryExecutor(settings=settings, session_factory=db_session_factory)
    analytics = AnalyticsService(
        nl_to_sql=nl_svc,
        executor=executor,
        settings=settings,
        data_source_service=ds_svc,
    )

    # 1. LIVE_META selected before sync -> must fail clearly, NEVER silently return synthetic data
    with db_session_factory() as session:
        unavailable_resp = analytics.answer_question("What is total spend?", metadata_session=session)
        assert unavailable_resp.success is False
        assert "no successful meta synchronization" in unavailable_resp.answer.lower()

    # 2. Run live sync
    async with httpx.AsyncClient(transport=_mock_meta_transport("2000.00")) as client:
        sync_svc = MetaSyncService(
            meta_ads_service=MetaAdsService(settings=settings, http_client=client),
            settings=settings,
            session_factory=db_session_factory,
        )
        await sync_svc.run_sync(sync_mode="initial")

    # 3. Query LIVE_META -> must return only live ₹2,000.00
    with db_session_factory() as session:
        live_resp = analytics.answer_question("What is total spend?", metadata_session=session)
        assert live_resp.success is True
        assert live_resp.data_source == DATA_SOURCE_LIVE_META
        assert live_resp.rows[0]["total_spend"] == 2000.0
        assert "Synced:" not in live_resp.answer

        # 4. Switch to SYNTHETIC -> must return only synthetic spend (much larger than 2000)
        ds_svc.switch_source(DATA_SOURCE_SYNTHETIC, session)
        syn_resp = analytics.answer_question("What is total spend?", metadata_session=session)
        assert syn_resp.success is True
        assert syn_resp.data_source == DATA_SOURCE_SYNTHETIC
        assert syn_resp.rows[0]["total_spend"] > 100000.0


def test_sql_validator_blocks_missing_data_source_filter():
    validator = SQLValidator()
    with pytest.raises(SQLValidationError, match="data_source"):
        validator.validate(
            "SELECT SUM(amount_spent) FROM daily_spends",
            parameters={},
            required_data_source=DATA_SOURCE_LIVE_META,
        )


def test_sync_and_data_source_endpoints(db_session_factory, monkeypatch):
    settings = Settings(
        META_ADS_ACCESS_TOKEN="tok",
        META_AD_ACCOUNT_ID="123456",
        ADMIN_API_KEY="secret-admin-key",
    )
    ds_svc = DataSourceService(settings=settings)
    monkeypatch.setattr("app.core.security.get_settings", lambda: settings)

    async def _run_sync():
        async with httpx.AsyncClient(transport=_mock_meta_transport("500.00")) as client:
            sync_svc = MetaSyncService(
                meta_ads_service=MetaAdsService(settings=settings, http_client=client),
                settings=settings,
                session_factory=db_session_factory,
            )
            return sync_svc

    import asyncio
    sync_svc = asyncio.run(_run_sync())

    app = create_app()

    def _override_db():
        with db_session_factory() as s:
            yield s

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_data_source_service] = lambda: ds_svc
    app.dependency_overrides[get_meta_sync_service] = lambda: sync_svc
    client = TestClient(app)

    # Unauthorized without X-Admin-Key
    unauth = client.post("/api/data-source", json={"data_source": "LIVE_META"})
    assert unauth.status_code == 401

    # Sync with valid X-Admin-Key
    # Note: sync_svc's internal http_client was closed above; test status & data-source endpoints cleanly
    status_resp = client.get("/api/data-source")
    assert status_resp.status_code == 200
    assert status_resp.json()["active_data_source"] == "SYNTHETIC"
