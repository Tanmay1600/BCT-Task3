"""Aggregate marketing metric calculations with safe zero-denominator handling."""

from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class MarketingMetrics:
    """Computed aggregate marketing KPIs."""

    total_spend: Decimal
    total_impressions: int
    total_clicks: int
    total_conversions: int
    total_revenue: Decimal
    cpc: Decimal | None
    cpa: Decimal | None
    ctr_pct: Decimal | None
    conversion_rate_pct: Decimal | None
    roas: Decimal | None


def calculate_metrics(
    total_spend: Decimal | float | int,
    total_impressions: int,
    total_clicks: int,
    total_conversions: int,
    total_revenue: Decimal | float | int = 0,
) -> MarketingMetrics:
    """
    Calculate aggregate marketing KPIs using aggregate ratios.

    Safely returns None when a denominator (clicks, conversions, impressions, spend) is 0.
    """
    spend = Decimal(str(total_spend or 0)).quantize(Decimal("0.01"))
    revenue = Decimal(str(total_revenue or 0)).quantize(Decimal("0.01"))
    impressions = int(total_impressions or 0)
    clicks = int(total_clicks or 0)
    conversions = int(total_conversions or 0)

    cpc = (spend / Decimal(clicks)).quantize(Decimal("0.01")) if clicks > 0 else None
    cpa = (spend / Decimal(conversions)).quantize(Decimal("0.01")) if conversions > 0 else None
    ctr_pct = (
        (Decimal(clicks) / Decimal(impressions) * Decimal("100")).quantize(Decimal("0.01"))
        if impressions > 0
        else None
    )
    conversion_rate_pct = (
        (Decimal(conversions) / Decimal(clicks) * Decimal("100")).quantize(Decimal("0.01"))
        if clicks > 0
        else None
    )
    roas = (revenue / spend).quantize(Decimal("0.01")) if spend > 0 else None

    return MarketingMetrics(
        total_spend=spend,
        total_impressions=impressions,
        total_clicks=clicks,
        total_conversions=conversions,
        total_revenue=revenue,
        cpc=cpc,
        cpa=cpa,
        ctr_pct=ctr_pct,
        conversion_rate_pct=conversion_rate_pct,
        roas=roas,
    )
