"""Live Meta Marketing API synchronization service (initial & incremental)."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings
from app.core.logging import get_logger
from app.database.connection import get_session_factory
from app.database.models import (
    DATA_SOURCE_LIVE_META,
    AdSet,
    Campaign,
    DailySpend,
    MetaAdAccount,
    Platform,
    SyncRun,
)
from app.services.meta_ads_service import MetaAdsAPIError, MetaAdsService
from app.services.meta_normalizer import (
    normalize_ad_set,
    normalize_campaign,
    normalize_insight_row,
)
from app.utils.date_parser import get_business_today

logger = get_logger(__name__)


class MetaSyncService:
    """Orchestrates safe, idempotent synchronization of live Meta ads data into PostgreSQL."""

    def __init__(
        self,
        meta_ads_service: MetaAdsService | None = None,
        settings: Settings | None = None,
        session_factory: sessionmaker[Session] | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.meta_ads_service = meta_ads_service or MetaAdsService(settings=self.settings)
        self.session_factory = session_factory or get_session_factory()

    def _conversion_action_types(self) -> set[str]:
        return {
            item.strip()
            for item in self.settings.default_conversion_action_types.split(",")
            if item.strip()
        }

    async def run_sync(
        self,
        sync_mode: str = "incremental",
        lookback_days: int | None = None,
    ) -> SyncRun:
        """
        Synchronize Meta account, campaigns, ad sets, and daily insights into PostgreSQL.

        Never modifies or deletes existing SYNTHETIC records. On failure, existing
        live and synthetic records remain untouched and the failure is recorded in SyncRun.
        """
        days = lookback_days or (
            self.settings.meta_sync_lookback_days
            if sync_mode == "initial"
            else self.settings.meta_sync_refresh_days
        )
        ad_account_id = self.settings.normalized_ad_account_id or "unconfigured"

        with self.session_factory() as session:
            sync_run = SyncRun(
                data_source=DATA_SOURCE_LIVE_META,
                ad_account_id=ad_account_id,
                sync_mode=sync_mode,
                status="running",
                lookback_days=days,
            )
            session.add(sync_run)
            session.commit()
            session.refresh(sync_run)
            sync_id = sync_run.sync_id

        try:
            await self.meta_ads_service.verify_permissions()
            account_raw = await self.meta_ads_service.fetch_account_info()
            campaigns_raw = await self.meta_ads_service.fetch_campaigns()
            ad_sets_raw = await self.meta_ads_service.fetch_ad_sets()

            today = get_business_today(self.settings.app_timezone)
            start_date = today - timedelta(days=max(0, days - 1))
            insights_raw = await self.meta_ads_service.fetch_daily_insights(
                start_date=start_date,
                end_date=today,
                level="adset",
            )

            counts = self._persist_live_data(
                account_raw=account_raw,
                campaigns_raw=campaigns_raw,
                ad_sets_raw=ad_sets_raw,
                insights_raw=insights_raw,
                fallback_date=today,
            )

            with self.session_factory() as session:
                run = session.get(SyncRun, sync_id)
                assert run is not None
                run.status = "success"
                run.campaigns_synced = counts["campaigns"]
                run.ad_sets_synced = counts["ad_sets"]
                run.insights_synced = counts["insights"]
                run.completed_at = datetime.now(UTC)
                session.commit()
                session.refresh(run)
                return run

        except Exception as exc:
            logger.error("Live Meta synchronization failed: %s", exc)
            with self.session_factory() as session:
                run = session.get(SyncRun, sync_id)
                if run is not None:
                    run.status = "failed"
                    run.error_message = str(exc)[:1000]
                    run.completed_at = datetime.now(UTC)
                    session.commit()
                    session.refresh(run)
                    return run
            raise MetaAdsAPIError(f"Synchronization failed: {exc}") from exc

    def _persist_live_data(
        self,
        account_raw: dict,
        campaigns_raw: list[dict],
        ad_sets_raw: list[dict],
        insights_raw: list[dict],
        fallback_date,
    ) -> dict[str, int]:
        """Upsert live Meta entities into PostgreSQL inside a single transaction."""
        acct_id = str(account_raw.get("id") or self.settings.normalized_ad_account_id)
        currency = account_raw.get("currency")
        now_utc = datetime.now(UTC)
        conv_types = self._conversion_action_types()

        with self.session_factory() as session:
            # 1. Upsert MetaAdAccount
            acct = session.scalar(
                select(MetaAdAccount).where(MetaAdAccount.ad_account_id == acct_id)
            )
            if acct is None:
                acct = MetaAdAccount(ad_account_id=acct_id)
                session.add(acct)
            acct.account_name = account_raw.get("name")
            acct.account_status = account_raw.get("account_status")
            acct.currency = currency
            acct.timezone_name = account_raw.get("timezone_name")
            acct.last_synced_at = now_utc
            session.flush()

            # 2. Ensure Meta platform exists
            meta_platform = session.scalar(
                select(Platform).where(Platform.platform_name == "Meta")
            )
            if meta_platform is None:
                meta_platform = Platform(platform_name="Meta")
                session.add(meta_platform)
                session.flush()

            # 3. Upsert LIVE_META campaigns
            campaign_by_ext: dict[str, Campaign] = {}
            for raw_c in campaigns_raw:
                norm_c = normalize_campaign(
                    raw_c,
                    ad_account_id=acct_id,
                    currency=currency,
                    fallback_date=fallback_date,
                )
                ext_cid = norm_c["external_campaign_id"]
                campaign = session.scalar(
                    select(Campaign).where(
                        Campaign.data_source == DATA_SOURCE_LIVE_META,
                        Campaign.external_campaign_id == ext_cid,
                    )
                )
                if campaign is None:
                    campaign = Campaign(
                        data_source=DATA_SOURCE_LIVE_META,
                        platform_id=meta_platform.platform_id,
                        **norm_c,
                    )
                    session.add(campaign)
                else:
                    for key, val in norm_c.items():
                        setattr(campaign, key, val)
                session.flush()
                campaign_by_ext[ext_cid] = campaign

            # 4. Upsert LIVE_META ad sets
            ad_set_by_ext: dict[str, AdSet] = {}
            for raw_a in ad_sets_raw:
                norm_a = normalize_ad_set(raw_a)
                ext_aid = norm_a["external_ad_set_id"]
                ext_cid = norm_a.pop("external_campaign_id")
                parent_campaign = campaign_by_ext.get(ext_cid)
                if parent_campaign is None:
                    parent_campaign = session.scalar(
                        select(Campaign).where(
                            Campaign.data_source == DATA_SOURCE_LIVE_META,
                            Campaign.external_campaign_id == ext_cid,
                        )
                    )
                if parent_campaign is None:
                    continue

                ad_set = session.scalar(
                    select(AdSet).where(
                        AdSet.data_source == DATA_SOURCE_LIVE_META,
                        AdSet.external_ad_set_id == ext_aid,
                    )
                )
                if ad_set is None:
                    ad_set = AdSet(
                        data_source=DATA_SOURCE_LIVE_META,
                        campaign_id=parent_campaign.campaign_id,
                        **norm_a,
                    )
                    session.add(ad_set)
                else:
                    ad_set.campaign_id = parent_campaign.campaign_id
                    for key, val in norm_a.items():
                        setattr(ad_set, key, val)
                session.flush()
                ad_set_by_ext[ext_aid] = ad_set

            # 5. Upsert LIVE_META daily insights
            insights_count = 0
            for raw_i in insights_raw:
                norm_i = normalize_insight_row(
                    raw_i,
                    conversion_action_types=conv_types,
                    currency=currency,
                )
                ext_cid = norm_i.pop("external_campaign_id")
                ext_aid = norm_i.pop("external_ad_set_id")

                parent_campaign = campaign_by_ext.get(ext_cid)
                if parent_campaign is None:
                    continue
                parent_ad_set = ad_set_by_ext.get(ext_aid) if ext_aid else None
                ad_set_pk = parent_ad_set.ad_set_id if parent_ad_set else None

                existing_spend = session.scalar(
                    select(DailySpend).where(
                        DailySpend.data_source == DATA_SOURCE_LIVE_META,
                        DailySpend.campaign_id == parent_campaign.campaign_id,
                        DailySpend.ad_set_id == ad_set_pk,
                        DailySpend.spend_date == norm_i["spend_date"],
                    )
                )
                if existing_spend is None:
                    session.add(
                        DailySpend(
                            data_source=DATA_SOURCE_LIVE_META,
                            campaign_id=parent_campaign.campaign_id,
                            ad_set_id=ad_set_pk,
                            **norm_i,
                        )
                    )
                else:
                    for key, val in norm_i.items():
                        setattr(existing_spend, key, val)
                insights_count += 1

            session.commit()
            return {
                "campaigns": len(campaign_by_ext),
                "ad_sets": len(ad_set_by_ext),
                "insights": insights_count,
            }
