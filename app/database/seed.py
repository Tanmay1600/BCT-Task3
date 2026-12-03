"""Reproducible, idempotent synthetic data seeder for marketing_analytics."""

import argparse
import random
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.logging import get_logger, setup_logging
from app.database.connection import get_session_factory
from app.database.models import AdSet, Campaign, DailySpend, Platform
from app.utils.date_parser import get_business_today

logger = get_logger(__name__)


@dataclass(frozen=True)
class SeedSummary:
    """Counts of entities present after seeding."""

    platforms: int
    campaigns: int
    ad_sets: int
    daily_spends: int
    days_covered: int


@dataclass(frozen=True)
class _CampaignBlueprint:
    name: str
    platform: str
    status: str
    objective: str
    start_offset_days: int
    end_offset_days: int | None
    base_daily_budget: float
    ctr_range: tuple[float, float]
    cvr_range: tuple[float, float]
    aov_range: tuple[float, float]
    zero_conversions: bool = False
    ad_sets: tuple[tuple[str, str, float], ...] = ()


CAMPAIGN_BLUEPRINTS: tuple[_CampaignBlueprint, ...] = (
    _CampaignBlueprint(
        name="Summer Sale",
        platform="Meta",
        status="active",
        objective="Conversions",
        start_offset_days=65,
        end_offset_days=None,
        base_daily_budget=4500.0,
        ctr_range=(0.018, 0.032),
        cvr_range=(0.045, 0.085),
        aov_range=(1200.0, 2100.0),
        ad_sets=(
            ("Lookalike 1% - Metro Cities", "Age 22-40, Lookalike Purchasers, Tier-1 India", 2500.0),
            ("Retargeting - Cart Abandoners", "Website Visitors 14d, Dynamic Product Ads", 2000.0),
        ),
    ),
    _CampaignBlueprint(
        name="Lead Generation",
        platform="Google",
        status="active",
        objective="Leads",
        start_offset_days=65,
        end_offset_days=None,
        base_daily_budget=3800.0,
        ctr_range=(0.035, 0.062),
        cvr_range=(0.050, 0.090),
        aov_range=(950.0, 1650.0),
        ad_sets=(
            ("High-Intent Search - Exact", "Exact match commercial keywords, Pan-India", 2200.0),
            ("Performance Max - Leads", "Cross-channel Search, Display, Discover", 1600.0),
        ),
    ),
    _CampaignBlueprint(
        name="Brand Awareness",
        platform="Meta",
        status="active",
        objective="Reach",
        start_offset_days=65,
        end_offset_days=None,
        base_daily_budget=2100.0,
        ctr_range=(0.008, 0.015),
        cvr_range=(0.0, 0.0),
        aov_range=(0.0, 0.0),
        zero_conversions=True,
        ad_sets=(
            ("Reels Video Views - Broad", "Age 18-35, Broad Interest, Reels & Stories", 1200.0),
            ("Feed Carousel - New Launch", "Urban Professionals, Feed Placement", 900.0),
        ),
    ),
    _CampaignBlueprint(
        name="Festive Mega Offer",
        platform="Google",
        status="active",
        objective="Sales",
        start_offset_days=45,
        end_offset_days=None,
        base_daily_budget=5200.0,
        ctr_range=(0.028, 0.048),
        cvr_range=(0.040, 0.075),
        aov_range=(1500.0, 2600.0),
        ad_sets=(
            ("Shopping - Top SKUs", "Google Shopping feed, Top 50 Margin Products", 3000.0),
            ("Search - Brand + Offer", "Branded & Promo Keywords", 2200.0),
        ),
    ),
    _CampaignBlueprint(
        name="B2B SaaS Demo",
        platform="LinkedIn",
        status="active",
        objective="Lead Generation",
        start_offset_days=60,
        end_offset_days=None,
        base_daily_budget=3200.0,
        ctr_range=(0.009, 0.018),
        cvr_range=(0.030, 0.065),
        aov_range=(2800.0, 4500.0),
        ad_sets=(
            ("Decision Makers - Tech", "VP/Director/CXO in SaaS & FinTech", 1800.0),
            ("Marketing Heads - Mid-Market", "CMO/Head of Growth, 50-500 Employees", 1400.0),
        ),
    ),
    _CampaignBlueprint(
        name="App Install Sprint",
        platform="Meta",
        status="active",
        objective="App Installs",
        start_offset_days=50,
        end_offset_days=None,
        base_daily_budget=2600.0,
        ctr_range=(0.015, 0.026),
        cvr_range=(0.060, 0.110),
        aov_range=(600.0, 1100.0),
        ad_sets=(
            ("Android Tier-1 & Tier-2", "Android 11+, Age 18-34", 1500.0),
            ("iOS High-Value Users", "iOS 16+, Metro Cities", 1100.0),
        ),
    ),
    _CampaignBlueprint(
        name="YouTube Product Launch",
        platform="YouTube",
        status="active",
        objective="Video Views",
        start_offset_days=55,
        end_offset_days=None,
        base_daily_budget=1800.0,
        ctr_range=(0.006, 0.012),
        cvr_range=(0.0, 0.0),
        aov_range=(0.0, 0.0),
        zero_conversions=True,
        ad_sets=(
            ("In-Stream Skippable - Tech", "Tech Enthusiasts, In-Stream 30s", 1000.0),
            ("Shorts Discovery", "YouTube Shorts, Age 18-30", 800.0),
        ),
    ),
    _CampaignBlueprint(
        name="Monsoon Clearance",
        platform="Meta",
        status="completed",
        objective="Sales",
        start_offset_days=65,
        end_offset_days=20,
        base_daily_budget=2800.0,
        ctr_range=(0.020, 0.035),
        cvr_range=(0.035, 0.065),
        aov_range=(1100.0, 1900.0),
        ad_sets=(
            ("Dynamic Catalog - Clearance", "Broad + Retargeting 30d", 1600.0),
            ("Story Ads - Flash Deals", "Stories & Reels, Age 20-38", 1200.0),
        ),
    ),
    _CampaignBlueprint(
        name="Enterprise Webinar",
        platform="LinkedIn",
        status="paused",
        objective="Registrations",
        start_offset_days=58,
        end_offset_days=8,
        base_daily_budget=2400.0,
        ctr_range=(0.008, 0.015),
        cvr_range=(0.025, 0.050),
        aov_range=(1800.0, 3200.0),
        ad_sets=(
            ("Enterprise IT Leaders", "CIO/CTO/IT Directors, 500+ Employees", 1400.0),
            ("Data Engineering Leads", "Head of Data / Analytics", 1000.0),
        ),
    ),
    _CampaignBlueprint(
        name="Competitor Conquesting",
        platform="Google",
        status="paused",
        objective="Traffic",
        start_offset_days=50,
        end_offset_days=5,
        base_daily_budget=1900.0,
        ctr_range=(0.022, 0.040),
        cvr_range=(0.015, 0.035),
        aov_range=(900.0, 1500.0),
        ad_sets=(
            ("Competitor Brand Terms", "Competitor comparison search terms", 1100.0),
            ("Alternative Solution Keywords", "Category + alternative intent", 800.0),
        ),
    ),
)


def seed_database(
    session: Session,
    reference_date: date | None = None,
    seed: int = 42,
    days: int = 65,
) -> SeedSummary:
    """
    Populate platforms, campaigns, ad_sets, and daily_spends idempotently.

    Uses a deterministic PRNG and dynamic reference_date so the dataset
    always covers at least 60 days up to today without duplicating rows.
    """
    settings = get_settings()
    today = reference_date or get_business_today(settings.app_timezone)
    rng = random.Random(seed)

    # 1. Platforms
    platform_names = sorted({bp.platform for bp in CAMPAIGN_BLUEPRINTS})
    platform_map: dict[str, Platform] = {}
    for pname in platform_names:
        existing = session.scalar(select(Platform).where(Platform.platform_name == pname))
        if existing is None:
            existing = Platform(platform_name=pname)
            session.add(existing)
            session.flush()
        platform_map[pname] = existing

    # 2. Campaigns & Ad Sets
    campaign_map: dict[str, Campaign] = {}
    ad_set_map: dict[tuple[int, str], AdSet] = {}

    for bp in CAMPAIGN_BLUEPRINTS:
        start_dt = today - timedelta(days=bp.start_offset_days)
        end_dt = (today - timedelta(days=bp.end_offset_days)) if bp.end_offset_days is not None else None
        platform = platform_map[bp.platform]

        campaign = session.scalar(select(Campaign).where(Campaign.campaign_name == bp.name))
        if campaign is None:
            campaign = Campaign(
                campaign_name=bp.name,
                platform_id=platform.platform_id,
                status=bp.status,
                objective=bp.objective,
                start_date=start_dt,
                end_date=end_dt,
            )
            session.add(campaign)
            session.flush()
        campaign_map[bp.name] = campaign

        for ad_set_name, targeting, budget in bp.ad_sets:
            ad_set = session.scalar(
                select(AdSet).where(
                    AdSet.campaign_id == campaign.campaign_id,
                    AdSet.ad_set_name == ad_set_name,
                )
            )
            if ad_set is None:
                ad_set = AdSet(
                    campaign_id=campaign.campaign_id,
                    ad_set_name=ad_set_name,
                    targeting_summary=targeting,
                    daily_budget=Decimal(f"{budget:.2f}"),
                )
                session.add(ad_set)
                session.flush()
            ad_set_map[(campaign.campaign_id, ad_set_name)] = ad_set

    # 3. Daily Spends
    window_start = today - timedelta(days=days - 1)
    for bp in CAMPAIGN_BLUEPRINTS:
        campaign = campaign_map[bp.name]
        active_end = campaign.end_date or today

        for day_offset in range(days):
            current_day = window_start + timedelta(days=day_offset)
            if current_day < campaign.start_date or current_day > active_end:
                continue

            # Weekend multiplier for realistic variance
            weekend_factor = 1.12 if current_day.weekday() >= 5 else 1.0

            for ad_set_name, _, budget in bp.ad_sets:
                ad_set = ad_set_map[(campaign.campaign_id, ad_set_name)]

                existing_spend = session.scalar(
                    select(DailySpend).where(
                        DailySpend.campaign_id == campaign.campaign_id,
                        DailySpend.ad_set_id == ad_set.ad_set_id,
                        DailySpend.spend_date == current_day,
                    )
                )
                if existing_spend is not None:
                    continue

                spend_val = round(
                    budget * rng.uniform(0.72, 1.18) * weekend_factor,
                    2,
                )
                # Realistic CPM between ₹80 and ₹320 depending on platform
                cpm = rng.uniform(110.0, 290.0) if bp.platform != "LinkedIn" else rng.uniform(260.0, 520.0)
                impressions = max(100, int((spend_val / cpm) * 1000))

                ctr = rng.uniform(*bp.ctr_range)
                clicks = min(impressions, max(1, int(impressions * ctr)))

                if bp.zero_conversions:
                    conversions = 0
                    revenue = 0.0
                else:
                    cvr = rng.uniform(*bp.cvr_range)
                    conversions = min(clicks, int(clicks * cvr))
                    aov = rng.uniform(*bp.aov_range)
                    revenue = round(conversions * aov, 2)

                session.add(
                    DailySpend(
                        campaign_id=campaign.campaign_id,
                        ad_set_id=ad_set.ad_set_id,
                        spend_date=current_day,
                        amount_spent=Decimal(f"{spend_val:.2f}"),
                        impressions=impressions,
                        clicks=clicks,
                        conversions=conversions,
                        revenue=Decimal(f"{revenue:.2f}"),
                    )
                )

    session.commit()

    platforms_count = session.query(Platform).count()
    campaigns_count = session.query(Campaign).count()
    ad_sets_count = session.query(AdSet).count()
    spends_count = session.query(DailySpend).count()

    return SeedSummary(
        platforms=platforms_count,
        campaigns=campaigns_count,
        ad_sets=ad_sets_count,
        daily_spends=spends_count,
        days_covered=days,
    )


def main() -> None:
    """CLI entrypoint for seeding the PostgreSQL database."""
    parser = argparse.ArgumentParser(description="Seed marketing_analytics with synthetic data.")
    parser.add_argument("--seed", type=int, default=42, help="Random seed for deterministic data.")
    parser.add_argument("--days", type=int, default=65, help="Number of days of history to generate.")
    args = parser.parse_args()

    setup_logging()
    factory = get_session_factory()
    with factory() as session:
        summary = seed_database(session=session, seed=args.seed, days=args.days)
        logger.info(
            "Seed complete: platforms=%d, campaigns=%d, ad_sets=%d, daily_spends=%d, days=%d",
            summary.platforms,
            summary.campaigns,
            summary.ad_sets,
            summary.daily_spends,
            summary.days_covered,
        )


if __name__ == "__main__":
    main()
