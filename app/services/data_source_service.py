"""Centralized data-source selection and isolation service (SYNTHETIC vs LIVE_META)."""

from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.database.models import (
    DATA_SOURCE_LIVE_META,
    DATA_SOURCE_SYNTHETIC,
    VALID_DATA_SOURCES,
    AdSet,
    AppState,
    Campaign,
    DailySpend,
    SyncRun,
)


class DataSourceError(ValueError):
    """Raised when an invalid or unavailable data source is requested."""


class DataSourceService:
    """Manages active data source state and enforces strict source isolation."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        configured = self.settings.active_data_source.strip().upper()
        self._active_source: str = (
            configured if configured in VALID_DATA_SOURCES else DATA_SOURCE_SYNTHETIC
        )

    @property
    def active_source(self) -> str:
        """Return currently active data source ('SYNTHETIC' or 'LIVE_META')."""
        return self._active_source

    def sync_from_db(self, session: Session) -> str:
        """Load persisted active_data_source from app_state if present."""
        try:
            row = session.get(AppState, "active_data_source")
            if row and row.value in VALID_DATA_SOURCES:
                self._active_source = row.value
        except Exception:
            pass
        return self._active_source

    def get_source_counts(self, session: Session, source: str) -> dict[str, int]:
        """Return record counts for a specific data source."""
        campaigns = (
            session.scalar(
                select(func.count()).select_from(Campaign).where(Campaign.data_source == source)
            )
            or 0
        )
        ad_sets = (
            session.scalar(
                select(func.count()).select_from(AdSet).where(AdSet.data_source == source)
            )
            or 0
        )
        daily_spends = (
            session.scalar(
                select(func.count()).select_from(DailySpend).where(DailySpend.data_source == source)
            )
            or 0
        )
        return {
            "campaigns": int(campaigns),
            "ad_sets": int(ad_sets),
            "daily_spends": int(daily_spends),
        }

    def get_last_successful_sync(self, session: Session) -> SyncRun | None:
        """Return the most recent successful SyncRun for LIVE_META."""
        return session.scalar(
            select(SyncRun)
            .where(SyncRun.data_source == DATA_SOURCE_LIVE_META, SyncRun.status == "success")
            .order_by(SyncRun.completed_at.desc(), SyncRun.sync_id.desc())
            .limit(1)
        )

    def validate_source_available(
        self,
        source: str,
        session: Session,
    ) -> tuple[bool, str | None, datetime | None]:
        """
        Check whether `source` has usable data in PostgreSQL.

        Returns (is_available, reason_if_unavailable, last_synced_at).
        """
        if source not in VALID_DATA_SOURCES:
            return False, f"Unsupported data source '{source}'.", None

        if source == DATA_SOURCE_SYNTHETIC:
            counts = self.get_source_counts(session, DATA_SOURCE_SYNTHETIC)
            if counts["daily_spends"] == 0 and counts["campaigns"] == 0:
                return False, "No synthetic records found. Run the database seeder first.", None
            return True, None, None

        last_sync = self.get_last_successful_sync(session)
        if last_sync is None:
            return (
                False,
                "LIVE_META is selected, but no successful Meta synchronization has been completed yet.",
                None,
            )
        counts = self.get_source_counts(session, DATA_SOURCE_LIVE_META)
        if counts["campaigns"] == 0:
            return (
                False,
                "LIVE_META is selected, but no live Meta campaigns are stored.",
                last_sync.completed_at,
            )
        return True, None, last_sync.completed_at

    def switch_source(self, target_source: str, session: Session) -> dict[str, object]:
        """Switch active data source after verifying target availability."""
        normalized = target_source.strip().upper()
        if normalized not in VALID_DATA_SOURCES:
            raise DataSourceError(
                f"Invalid data source '{target_source}'. Supported: {', '.join(VALID_DATA_SOURCES)}."
            )

        available, reason, last_synced_at = self.validate_source_available(normalized, session)
        if not available:
            raise DataSourceError(reason or f"Data source '{normalized}' is not available.")

        self._active_source = normalized
        try:
            row = session.get(AppState, "active_data_source")
            if row is None:
                session.add(AppState(key="active_data_source", value=normalized))
            else:
                row.value = normalized
            session.commit()
        except Exception:
            session.rollback()
        return {
            "active_data_source": self._active_source,
            "last_synced_at": last_synced_at.isoformat() if last_synced_at else None,
        }

    def get_status(self, session: Session) -> dict[str, object]:
        """Return full status of both data sources and the active selection."""
        self.sync_from_db(session)
        syn_counts = self.get_source_counts(session, DATA_SOURCE_SYNTHETIC)
        live_counts = self.get_source_counts(session, DATA_SOURCE_LIVE_META)
        live_ok, live_reason, last_synced_at = self.validate_source_available(
            DATA_SOURCE_LIVE_META, session
        )
        return {
            "active_data_source": self._active_source,
            "last_successful_sync_at": last_synced_at.isoformat() if last_synced_at else None,
            "live_meta_available": live_ok,
            "live_meta_status_detail": "ready" if live_ok else live_reason,
            "counts": {
                DATA_SOURCE_SYNTHETIC: syn_counts,
                DATA_SOURCE_LIVE_META: live_counts,
            },
        }


_data_source_service_singleton: DataSourceService | None = None


def get_data_source_service() -> DataSourceService:
    """Return shared DataSourceService singleton."""
    global _data_source_service_singleton
    if _data_source_service_singleton is None:
        _data_source_service_singleton = DataSourceService()
    return _data_source_service_singleton
