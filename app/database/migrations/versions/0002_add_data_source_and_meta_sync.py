"""Add data_source isolation, Meta external IDs, and sync tracking tables.

Revision ID: 0002_add_data_source_and_meta_sync
Revises: 0001_initial_schema
Create Date: 2026-12-03
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0002_data_source_meta_sync"
down_revision: Union[str, None] = "0001_initial_schema"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Campaigns: add data_source and Meta fields without touching existing synthetic rows
    op.add_column(
        "campaigns",
        sa.Column(
            "data_source",
            sa.String(length=20),
            nullable=False,
            server_default="SYNTHETIC",
        ),
    )
    op.add_column("campaigns", sa.Column("external_campaign_id", sa.String(length=100), nullable=True))
    op.add_column("campaigns", sa.Column("ad_account_id", sa.String(length=100), nullable=True))
    op.add_column("campaigns", sa.Column("effective_status", sa.String(length=50), nullable=True))
    op.add_column("campaigns", sa.Column("currency", sa.String(length=10), nullable=True))

    op.drop_constraint("campaigns_campaign_name_key", "campaigns", type_="unique")
    op.drop_constraint("ck_campaigns_status", "campaigns", type_="check")
    op.create_check_constraint(
        "ck_campaigns_status",
        "campaigns",
        "status IN ('active', 'paused', 'completed', 'archived')",
    )
    op.create_check_constraint(
        "ck_campaigns_data_source",
        "campaigns",
        "data_source IN ('SYNTHETIC', 'LIVE_META')",
    )
    op.create_unique_constraint(
        "uq_campaigns_source_name",
        "campaigns",
        ["data_source", "campaign_name"],
    )
    op.create_unique_constraint(
        "uq_campaigns_source_ext_id",
        "campaigns",
        ["data_source", "external_campaign_id"],
    )
    op.create_index("ix_campaigns_data_source", "campaigns", ["data_source"])
    op.create_index("ix_campaigns_external_id", "campaigns", ["external_campaign_id"])

    # 2. Ad sets: add data_source and Meta fields
    op.add_column(
        "ad_sets",
        sa.Column(
            "data_source",
            sa.String(length=20),
            nullable=False,
            server_default="SYNTHETIC",
        ),
    )
    op.add_column("ad_sets", sa.Column("external_ad_set_id", sa.String(length=100), nullable=True))
    op.add_column("ad_sets", sa.Column("lifetime_budget", sa.Numeric(precision=12, scale=2), nullable=True))
    op.add_column("ad_sets", sa.Column("status", sa.String(length=30), nullable=True))

    op.create_check_constraint(
        "ck_ad_sets_data_source",
        "ad_sets",
        "data_source IN ('SYNTHETIC', 'LIVE_META')",
    )
    op.create_unique_constraint(
        "uq_ad_sets_source_ext_id",
        "ad_sets",
        ["data_source", "external_ad_set_id"],
    )
    op.create_index("ix_ad_sets_data_source", "ad_sets", ["data_source"])
    op.create_index("ix_ad_sets_external_id", "ad_sets", ["external_ad_set_id"])

    # 3. Daily spends: add data_source and normalized Meta insights fields
    op.add_column(
        "daily_spends",
        sa.Column(
            "data_source",
            sa.String(length=20),
            nullable=False,
            server_default="SYNTHETIC",
        ),
    )
    op.add_column("daily_spends", sa.Column("reach", sa.BigInteger(), nullable=True))
    op.add_column("daily_spends", sa.Column("link_clicks", sa.Integer(), nullable=True))
    op.add_column("daily_spends", sa.Column("frequency", sa.Numeric(precision=10, scale=4), nullable=True))
    op.add_column("daily_spends", sa.Column("leads", sa.Integer(), nullable=True))
    op.add_column("daily_spends", sa.Column("purchases", sa.Integer(), nullable=True))
    op.add_column("daily_spends", sa.Column("add_to_cart", sa.Integer(), nullable=True))
    op.add_column("daily_spends", sa.Column("action_breakdown", sa.JSON(), nullable=True))
    op.add_column("daily_spends", sa.Column("currency", sa.String(length=10), nullable=True))

    op.create_check_constraint(
        "ck_daily_spends_data_source",
        "daily_spends",
        "data_source IN ('SYNTHETIC', 'LIVE_META')",
    )
    op.create_index("ix_daily_spends_source_date", "daily_spends", ["data_source", "spend_date"])

    # 4. Meta ad account metadata table
    op.create_table(
        "meta_ad_accounts",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("ad_account_id", sa.String(length=100), nullable=False),
        sa.Column("account_name", sa.String(length=255), nullable=True),
        sa.Column("account_status", sa.Integer(), nullable=True),
        sa.Column("currency", sa.String(length=10), nullable=True),
        sa.Column("timezone_name", sa.String(length=100), nullable=True),
        sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("ad_account_id"),
    )

    # 5. Sync run audit log table
    op.create_table(
        "sync_runs",
        sa.Column("sync_id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("data_source", sa.String(length=20), nullable=False),
        sa.Column("ad_account_id", sa.String(length=100), nullable=False),
        sa.Column("sync_mode", sa.String(length=30), nullable=False),
        sa.Column("status", sa.String(length=30), nullable=False),
        sa.Column("lookback_days", sa.Integer(), nullable=False),
        sa.Column("campaigns_synced", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("ad_sets_synced", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("insights_synced", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("sync_id"),
    )
    op.create_index("ix_sync_runs_status_completed", "sync_runs", ["status", "completed_at"])


def downgrade() -> None:
    op.drop_index("ix_sync_runs_status_completed", table_name="sync_runs")
    op.drop_table("sync_runs")
    op.drop_table("meta_ad_accounts")

    op.drop_index("ix_daily_spends_source_date", table_name="daily_spends")
    op.drop_constraint("ck_daily_spends_data_source", "daily_spends", type_="check")
    for col in (
        "currency",
        "action_breakdown",
        "add_to_cart",
        "purchases",
        "leads",
        "frequency",
        "link_clicks",
        "reach",
        "data_source",
    ):
        op.drop_column("daily_spends", col)

    op.drop_index("ix_ad_sets_external_id", table_name="ad_sets")
    op.drop_index("ix_ad_sets_data_source", table_name="ad_sets")
    op.drop_constraint("uq_ad_sets_source_ext_id", "ad_sets", type_="unique")
    op.drop_constraint("ck_ad_sets_data_source", "ad_sets", type_="check")
    for col in ("status", "lifetime_budget", "external_ad_set_id", "data_source"):
        op.drop_column("ad_sets", col)

    op.drop_index("ix_campaigns_external_id", table_name="campaigns")
    op.drop_index("ix_campaigns_data_source", table_name="campaigns")
    op.drop_constraint("uq_campaigns_source_ext_id", "campaigns", type_="unique")
    op.drop_constraint("uq_campaigns_source_name", "campaigns", type_="unique")
    op.drop_constraint("ck_campaigns_data_source", "campaigns", type_="check")
    op.drop_constraint("ck_campaigns_status", "campaigns", type_="check")
    op.create_check_constraint(
        "ck_campaigns_status",
        "campaigns",
        "status IN ('active', 'paused', 'completed')",
    )
    op.create_unique_constraint("campaigns_campaign_name_key", "campaigns", ["campaign_name"])
    for col in ("currency", "effective_status", "ad_account_id", "external_campaign_id", "data_source"):
        op.drop_column("campaigns", col)
