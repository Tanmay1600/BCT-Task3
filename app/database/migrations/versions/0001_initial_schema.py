"""Initial marketing analytics schema

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-03
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0001_initial_schema"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "platforms",
        sa.Column("platform_id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("platform_name", sa.String(length=100), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("platform_id"),
        sa.UniqueConstraint("platform_name"),
    )

    op.create_table(
        "campaigns",
        sa.Column("campaign_id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("campaign_name", sa.String(length=200), nullable=False),
        sa.Column("platform_id", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=30), nullable=False),
        sa.Column("objective", sa.String(length=120), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('active', 'paused', 'completed')",
            name="ck_campaigns_status",
        ),
        sa.CheckConstraint(
            "end_date IS NULL OR end_date >= start_date",
            name="ck_campaigns_dates",
        ),
        sa.ForeignKeyConstraint(
            ["platform_id"],
            ["platforms.platform_id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("campaign_id"),
        sa.UniqueConstraint("campaign_name"),
    )
    op.create_index("ix_campaigns_platform_id", "campaigns", ["platform_id"])
    op.create_index("ix_campaigns_status", "campaigns", ["status"])

    op.create_table(
        "ad_sets",
        sa.Column("ad_set_id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("campaign_id", sa.Integer(), nullable=False),
        sa.Column("ad_set_name", sa.String(length=200), nullable=False),
        sa.Column("targeting_summary", sa.Text(), nullable=False),
        sa.Column("daily_budget", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("daily_budget >= 0", name="ck_ad_sets_daily_budget"),
        sa.ForeignKeyConstraint(
            ["campaign_id"],
            ["campaigns.campaign_id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("ad_set_id"),
        sa.UniqueConstraint("campaign_id", "ad_set_name", name="uq_ad_sets_campaign_name"),
    )
    op.create_index("ix_ad_sets_campaign_id", "ad_sets", ["campaign_id"])

    op.create_table(
        "daily_spends",
        sa.Column("spend_id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("campaign_id", sa.Integer(), nullable=False),
        sa.Column("ad_set_id", sa.Integer(), nullable=True),
        sa.Column("spend_date", sa.Date(), nullable=False),
        sa.Column("amount_spent", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("impressions", sa.BigInteger(), nullable=False),
        sa.Column("clicks", sa.Integer(), nullable=False),
        sa.Column("conversions", sa.Integer(), nullable=False),
        sa.Column("revenue", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("amount_spent >= 0", name="ck_daily_spends_amount_spent"),
        sa.CheckConstraint("impressions >= 0", name="ck_daily_spends_impressions"),
        sa.CheckConstraint("clicks >= 0", name="ck_daily_spends_clicks"),
        sa.CheckConstraint("clicks <= impressions", name="ck_daily_spends_clicks_lte_impr"),
        sa.CheckConstraint("conversions >= 0", name="ck_daily_spends_conversions"),
        sa.CheckConstraint("conversions <= clicks", name="ck_daily_spends_conv_lte_clicks"),
        sa.CheckConstraint("revenue >= 0", name="ck_daily_spends_revenue"),
        sa.ForeignKeyConstraint(
            ["ad_set_id"],
            ["ad_sets.ad_set_id"],
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["campaign_id"],
            ["campaigns.campaign_id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("spend_id"),
        sa.UniqueConstraint(
            "campaign_id",
            "ad_set_id",
            "spend_date",
            name="uq_daily_spends_key",
        ),
    )
    op.create_index("ix_daily_spends_ad_set_id", "daily_spends", ["ad_set_id"])
    op.create_index(
        "ix_daily_spends_campaign_date",
        "daily_spends",
        ["campaign_id", "spend_date"],
    )
    op.create_index("ix_daily_spends_spend_date", "daily_spends", ["spend_date"])


def downgrade() -> None:
    op.drop_index("ix_daily_spends_spend_date", table_name="daily_spends")
    op.drop_index("ix_daily_spends_campaign_date", table_name="daily_spends")
    op.drop_index("ix_daily_spends_ad_set_id", table_name="daily_spends")
    op.drop_table("daily_spends")
    op.drop_index("ix_ad_sets_campaign_id", table_name="ad_sets")
    op.drop_table("ad_sets")
    op.drop_index("ix_campaigns_status", table_name="campaigns")
    op.drop_index("ix_campaigns_platform_id", table_name="campaigns")
    op.drop_table("campaigns")
    op.drop_table("platforms")
