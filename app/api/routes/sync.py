"""Endpoints for Meta Marketing API synchronization, live metadata, and data-source switching."""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import require_admin_key
from app.database.connection import get_db
from app.database.models import (
    DATA_SOURCE_LIVE_META,
    AdSet,
    Campaign,
    MetaAdAccount,
    SyncRun,
)
from app.schemas.sync import DataSourceSwitchRequest, MetaSyncRequest
from app.services.data_source_service import (
    DataSourceError,
    DataSourceService,
    get_data_source_service,
)
from app.services.meta_ads_service import MetaAdsAPIError
from app.services.meta_sync_service import MetaSyncService

router = APIRouter(prefix="/api", tags=["Meta Sync & Data Source"])


def get_meta_sync_service() -> MetaSyncService:
    """Dependency provider for MetaSyncService."""
    return MetaSyncService()


@router.post("/sync/meta", dependencies=[Depends(require_admin_key)])
async def trigger_meta_sync(
    payload: MetaSyncRequest | None = None,
    sync_service: MetaSyncService = Depends(get_meta_sync_service),
) -> dict[str, object]:
    """Start manual initial or incremental synchronization from Meta Marketing API."""
    req = payload or MetaSyncRequest()
    try:
        run = await sync_service.run_sync(
            sync_mode=req.mode,
            lookback_days=req.lookback_days,
        )
    except MetaAdsAPIError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc

    return {
        "sync_id": run.sync_id,
        "status": run.status,
        "sync_mode": run.sync_mode,
        "ad_account_id": run.ad_account_id,
        "lookback_days": run.lookback_days,
        "campaigns_synced": run.campaigns_synced,
        "ad_sets_synced": run.ad_sets_synced,
        "insights_synced": run.insights_synced,
        "error_message": run.error_message,
        "started_at": run.started_at.isoformat() if run.started_at else None,
        "completed_at": run.completed_at.isoformat() if run.completed_at else None,
    }


@router.get("/sync/meta/status")
def get_meta_sync_status(db: Session = Depends(get_db)) -> dict[str, object]:
    """Return the latest Meta synchronization run status."""
    latest = db.scalar(
        select(SyncRun).order_by(SyncRun.sync_id.desc()).limit(1)
    )
    if latest is None:
        return {"status": "never_run", "latest_sync": None}

    return {
        "status": latest.status,
        "latest_sync": {
            "sync_id": latest.sync_id,
            "sync_mode": latest.sync_mode,
            "ad_account_id": latest.ad_account_id,
            "lookback_days": latest.lookback_days,
            "campaigns_synced": latest.campaigns_synced,
            "ad_sets_synced": latest.ad_sets_synced,
            "insights_synced": latest.insights_synced,
            "error_message": latest.error_message,
            "started_at": latest.started_at.isoformat() if latest.started_at else None,
            "completed_at": latest.completed_at.isoformat() if latest.completed_at else None,
        },
    }


@router.get("/meta/account")
def get_meta_account(db: Session = Depends(get_db)) -> dict[str, object]:
    """Return synchronized Meta advertising account metadata."""
    acct = db.scalar(select(MetaAdAccount).order_by(MetaAdAccount.id.desc()).limit(1))
    if acct is None:
        return {"configured": False, "account": None}

    return {
        "configured": True,
        "account": {
            "ad_account_id": acct.ad_account_id,
            "account_name": acct.account_name,
            "account_status": acct.account_status,
            "currency": acct.currency,
            "timezone_name": acct.timezone_name,
            "last_synced_at": acct.last_synced_at.isoformat() if acct.last_synced_at else None,
        },
    }


@router.get("/meta/campaigns")
def get_meta_campaigns(db: Session = Depends(get_db)) -> dict[str, object]:
    """Return synchronized LIVE_META campaigns."""
    rows = list(
        db.scalars(
            select(Campaign)
            .where(Campaign.data_source == DATA_SOURCE_LIVE_META)
            .order_by(Campaign.campaign_name)
        )
    )
    return {
        "count": len(rows),
        "campaigns": [
            {
                "campaign_id": c.campaign_id,
                "external_campaign_id": c.external_campaign_id,
                "campaign_name": c.campaign_name,
                "status": c.status,
                "effective_status": c.effective_status,
                "objective": c.objective,
                "currency": c.currency,
                "start_date": c.start_date.isoformat(),
                "end_date": c.end_date.isoformat() if c.end_date else None,
            }
            for c in rows
        ],
    }


@router.get("/meta/ad-sets")
def get_meta_ad_sets(db: Session = Depends(get_db)) -> dict[str, object]:
    """Return synchronized LIVE_META ad sets."""
    rows = list(
        db.scalars(
            select(AdSet)
            .where(AdSet.data_source == DATA_SOURCE_LIVE_META)
            .order_by(AdSet.ad_set_name)
        )
    )
    return {
        "count": len(rows),
        "ad_sets": [
            {
                "ad_set_id": a.ad_set_id,
                "external_ad_set_id": a.external_ad_set_id,
                "campaign_id": a.campaign_id,
                "ad_set_name": a.ad_set_name,
                "status": a.status,
                "daily_budget": float(a.daily_budget),
                "lifetime_budget": float(a.lifetime_budget) if a.lifetime_budget is not None else None,
                "targeting_summary": a.targeting_summary,
            }
            for a in rows
        ],
    }


@router.get("/data-source")
def get_data_source(
    db: Session = Depends(get_db),
    ds_service: DataSourceService = Depends(get_data_source_service),
) -> dict[str, object]:
    """Return active data source and per-source dataset statistics."""
    return ds_service.get_status(db)


@router.post("/data-source", dependencies=[Depends(require_admin_key)])
def switch_data_source(
    payload: DataSourceSwitchRequest,
    db: Session = Depends(get_db),
    ds_service: DataSourceService = Depends(get_data_source_service),
) -> dict[str, object]:
    """Switch active data source between SYNTHETIC and LIVE_META without deleting data."""
    try:
        result = ds_service.switch_source(payload.data_source, db)
    except DataSourceError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    return {**result, **ds_service.get_status(db)}
