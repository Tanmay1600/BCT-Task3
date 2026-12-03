"""SQLAlchemy ORM models for the marketing_analytics database."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


DATA_SOURCE_SYNTHETIC = "SYNTHETIC"
DATA_SOURCE_LIVE_META = "LIVE_META"
VALID_DATA_SOURCES = (DATA_SOURCE_SYNTHETIC, DATA_SOURCE_LIVE_META)


class Base(DeclarativeBase):
    """Base declarative class for all ORM models."""


class Platform(Base):
    """Advertising platform (e.g., Meta, Google, LinkedIn)."""

    __tablename__ = "platforms"

    platform_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    platform_name: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    campaigns: Mapped[list["Campaign"]] = relationship(
        "Campaign",
        back_populates="platform",
        cascade="all, delete-orphan",
    )


class Campaign(Base):
    """Marketing campaign belonging to a platform and data source."""

    __tablename__ = "campaigns"
    __table_args__ = (
        CheckConstraint(
            "status IN ('active', 'paused', 'completed', 'archived')",
            name="ck_campaigns_status",
        ),
        CheckConstraint(
            "data_source IN ('SYNTHETIC', 'LIVE_META')",
            name="ck_campaigns_data_source",
        ),
        CheckConstraint(
            "end_date IS NULL OR end_date >= start_date",
            name="ck_campaigns_dates",
        ),
        UniqueConstraint("data_source", "campaign_name", name="uq_campaigns_source_name"),
        UniqueConstraint("data_source", "external_campaign_id", name="uq_campaigns_source_ext_id"),
        Index("ix_campaigns_platform_id", "platform_id"),
        Index("ix_campaigns_status", "status"),
        Index("ix_campaigns_data_source", "data_source"),
        Index("ix_campaigns_external_id", "external_campaign_id"),
    )

    campaign_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    campaign_name: Mapped[str] = mapped_column(String(200), nullable=False)
    platform_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("platforms.platform_id", ondelete="CASCADE"),
        nullable=False,
    )
    data_source: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default=DATA_SOURCE_SYNTHETIC,
        server_default=DATA_SOURCE_SYNTHETIC,
    )
    external_campaign_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    ad_account_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="active")
    effective_status: Mapped[str | None] = mapped_column(String(50), nullable=True)
    objective: Mapped[str] = mapped_column(String(120), nullable=False)
    currency: Mapped[str | None] = mapped_column(String(10), nullable=True)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    platform: Mapped["Platform"] = relationship("Platform", back_populates="campaigns")
    ad_sets: Mapped[list["AdSet"]] = relationship(
        "AdSet",
        back_populates="campaign",
        cascade="all, delete-orphan",
    )
    daily_spends: Mapped[list["DailySpend"]] = relationship(
        "DailySpend",
        back_populates="campaign",
        cascade="all, delete-orphan",
    )


class AdSet(Base):
    """Ad set / ad group within a marketing campaign."""

    __tablename__ = "ad_sets"
    __table_args__ = (
        CheckConstraint("daily_budget >= 0", name="ck_ad_sets_daily_budget"),
        CheckConstraint(
            "data_source IN ('SYNTHETIC', 'LIVE_META')",
            name="ck_ad_sets_data_source",
        ),
        UniqueConstraint("campaign_id", "ad_set_name", name="uq_ad_sets_campaign_name"),
        UniqueConstraint("data_source", "external_ad_set_id", name="uq_ad_sets_source_ext_id"),
        Index("ix_ad_sets_campaign_id", "campaign_id"),
        Index("ix_ad_sets_data_source", "data_source"),
        Index("ix_ad_sets_external_id", "external_ad_set_id"),
    )

    ad_set_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    campaign_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("campaigns.campaign_id", ondelete="CASCADE"),
        nullable=False,
    )
    data_source: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default=DATA_SOURCE_SYNTHETIC,
        server_default=DATA_SOURCE_SYNTHETIC,
    )
    external_ad_set_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    ad_set_name: Mapped[str] = mapped_column(String(200), nullable=False)
    targeting_summary: Mapped[str] = mapped_column(Text, nullable=False)
    daily_budget: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    lifetime_budget: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    status: Mapped[str | None] = mapped_column(String(30), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    campaign: Mapped["Campaign"] = relationship("Campaign", back_populates="ad_sets")
    daily_spends: Mapped[list["DailySpend"]] = relationship(
        "DailySpend",
        back_populates="ad_set",
    )


class DailySpend(Base):
    """Daily advertising expenditure and performance metrics."""

    __tablename__ = "daily_spends"
    __table_args__ = (
        CheckConstraint("amount_spent >= 0", name="ck_daily_spends_amount_spent"),
        CheckConstraint("impressions >= 0", name="ck_daily_spends_impressions"),
        CheckConstraint("clicks >= 0", name="ck_daily_spends_clicks"),
        CheckConstraint("clicks <= impressions", name="ck_daily_spends_clicks_lte_impr"),
        CheckConstraint("conversions >= 0", name="ck_daily_spends_conversions"),
        CheckConstraint(
            "(data_source = 'LIVE_META') OR (conversions <= clicks)",
            name="ck_daily_spends_conv_lte_clicks",
        ),
        CheckConstraint("revenue >= 0", name="ck_daily_spends_revenue"),
        CheckConstraint(
            "data_source IN ('SYNTHETIC', 'LIVE_META')",
            name="ck_daily_spends_data_source",
        ),
        UniqueConstraint("campaign_id", "ad_set_id", "spend_date", name="uq_daily_spends_key"),
        Index("ix_daily_spends_spend_date", "spend_date"),
        Index("ix_daily_spends_campaign_date", "campaign_id", "spend_date"),
        Index("ix_daily_spends_ad_set_id", "ad_set_id"),
        Index("ix_daily_spends_source_date", "data_source", "spend_date"),
    )

    spend_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    campaign_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("campaigns.campaign_id", ondelete="CASCADE"),
        nullable=False,
    )
    ad_set_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("ad_sets.ad_set_id", ondelete="SET NULL"),
        nullable=True,
    )
    data_source: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default=DATA_SOURCE_SYNTHETIC,
        server_default=DATA_SOURCE_SYNTHETIC,
    )
    spend_date: Mapped[date] = mapped_column(Date, nullable=False)
    amount_spent: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    impressions: Mapped[int] = mapped_column(BigInteger, nullable=False)
    reach: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    clicks: Mapped[int] = mapped_column(Integer, nullable=False)
    link_clicks: Mapped[int | None] = mapped_column(Integer, nullable=True)
    frequency: Mapped[Decimal | None] = mapped_column(Numeric(10, 4), nullable=True)
    conversions: Mapped[int] = mapped_column(Integer, nullable=False)
    leads: Mapped[int | None] = mapped_column(Integer, nullable=True)
    purchases: Mapped[int | None] = mapped_column(Integer, nullable=True)
    add_to_cart: Mapped[int | None] = mapped_column(Integer, nullable=True)
    revenue: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, default=Decimal("0.00"))
    action_breakdown: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    currency: Mapped[str | None] = mapped_column(String(10), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    campaign: Mapped["Campaign"] = relationship("Campaign", back_populates="daily_spends")
    ad_set: Mapped["AdSet | None"] = relationship("AdSet", back_populates="daily_spends")


class MetaAdAccount(Base):
    """Metadata for a synchronized Meta Advertising Account."""

    __tablename__ = "meta_ad_accounts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ad_account_id: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    account_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    account_status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    currency: Mapped[str | None] = mapped_column(String(10), nullable=True)
    timezone_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class SyncRun(Base):
    """Audit log of live Meta synchronization runs."""

    __tablename__ = "sync_runs"
    __table_args__ = (
        Index("ix_sync_runs_status_completed", "status", "completed_at"),
    )

    sync_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    data_source: Mapped[str] = mapped_column(String(20), nullable=False, default=DATA_SOURCE_LIVE_META)
    ad_account_id: Mapped[str] = mapped_column(String(100), nullable=False)
    sync_mode: Mapped[str] = mapped_column(String(30), nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False)
    lookback_days: Mapped[int] = mapped_column(Integer, nullable=False)
    campaigns_synced: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    ad_sets_synced: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    insights_synced: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AppState(Base):
    """Persistent key-value state (e.g., active_data_source across restarts)."""

    __tablename__ = "app_state"

    key: Mapped[str] = mapped_column(String(50), primary_key=True)
    value: Mapped[str] = mapped_column(String(100), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )
