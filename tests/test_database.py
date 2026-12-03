"""Tests for database schema, constraints, seeding, and connectivity checks."""

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.core.config import Settings
from app.database.connection import check_db_connection
from app.database.models import AdSet, Campaign, DailySpend, Platform
from app.database.seed import seed_database


def test_seed_populates_realistic_dataset(db_session_factory):
    with db_session_factory() as session:
        platforms = session.query(Platform).count()
        campaigns = session.query(Campaign).count()
        ad_sets = session.query(AdSet).count()
        spends = session.query(DailySpend).count()

        assert platforms >= 3
        assert campaigns == 10
        assert ad_sets >= 20
        assert spends > 500

        min_date, max_date = session.execute(
            select(func.min(DailySpend.spend_date), func.max(DailySpend.spend_date))
        ).one()
        assert (max_date - min_date).days >= 60

        # Verify active, paused, and completed statuses exist
        statuses = set(session.scalars(select(Campaign.status)).all())
        assert {"active", "paused", "completed"}.issubset(statuses)

        # Verify at least one campaign has zero conversions
        zero_conv = session.execute(
            select(Campaign.campaign_name)
            .join(DailySpend, DailySpend.campaign_id == Campaign.campaign_id)
            .group_by(Campaign.campaign_id, Campaign.campaign_name)
            .having(func.sum(DailySpend.conversions) == 0)
        ).all()
        assert len(zero_conv) >= 1


def test_seed_is_idempotent(db_session_factory):
    with db_session_factory() as session:
        first_count = session.query(DailySpend).count()
        summary = seed_database(session=session, reference_date=date(2026, 12, 3), seed=42, days=65)
        assert summary.daily_spends == first_count
        assert summary.campaigns == 10


def test_daily_spend_constraints_reject_invalid_metrics(db_session_factory):
    with db_session_factory() as session:
        campaign = session.scalar(select(Campaign).limit(1))
        ad_set = session.scalar(select(AdSet).where(AdSet.campaign_id == campaign.campaign_id))

        # clicks > impressions must fail check constraint
        bad_row = DailySpend(
            campaign_id=campaign.campaign_id,
            ad_set_id=ad_set.ad_set_id,
            spend_date=date(2026, 1, 1),
            amount_spent=Decimal("100.00"),
            impressions=10,
            clicks=50,
            conversions=0,
            revenue=Decimal("0.00"),
        )
        session.add(bad_row)
        with pytest.raises(IntegrityError):
            session.flush()
        session.rollback()


def test_check_db_connection_when_unconfigured(monkeypatch):
    monkeypatch.setattr(
        "app.database.connection.get_settings",
        lambda: Settings(DATABASE_URL=""),
    )
    ok, detail = check_db_connection()
    assert ok is False
    assert "not configured" in detail
