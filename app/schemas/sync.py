"""Pydantic schemas for Meta synchronization and data-source switching endpoints."""

from pydantic import BaseModel, Field


class MetaSyncRequest(BaseModel):
    """Request body for POST /api/sync/meta."""

    mode: str = Field(default="incremental", pattern="^(initial|incremental)$")
    lookback_days: int | None = Field(default=None, ge=1, le=365)


class DataSourceSwitchRequest(BaseModel):
    """Request body for POST /api/data-source."""

    data_source: str = Field(..., description="Target data source: SYNTHETIC or LIVE_META.")
