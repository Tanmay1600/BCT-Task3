"""Allow view-through conversions > clicks for LIVE_META rows.

Revision ID: 0003_live_meta_conv_constraint
Revises: 0002_data_source_meta_sync
Create Date: 2026-12-03
"""

from typing import Sequence, Union

from alembic import op

revision: str = "0003_live_meta_conv_constraint"
down_revision: Union[str, None] = "0002_data_source_meta_sync"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_constraint("ck_daily_spends_conv_lte_clicks", "daily_spends", type_="check")
    op.create_check_constraint(
        "ck_daily_spends_conv_lte_clicks",
        "daily_spends",
        "(data_source = 'LIVE_META') OR (conversions <= clicks)",
    )


def downgrade() -> None:
    op.drop_constraint("ck_daily_spends_conv_lte_clicks", "daily_spends", type_="check")
    op.create_check_constraint(
        "ck_daily_spends_conv_lte_clicks",
        "daily_spends",
        "conversions <= clicks",
    )
