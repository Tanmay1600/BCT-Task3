"""Normalization layer for Meta Marketing API campaigns, ad sets, and insights."""

from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any


_LEAD_ACTION_TYPES = frozenset(
    {
        "lead",
        "onsite_conversion.lead_grouped",
        "offsite_conversion.fb_pixel_lead",
        "leadgen_grouped",
    }
)
_PURCHASE_ACTION_TYPES = frozenset(
    {
        "purchase",
        "omni_purchase",
        "offsite_conversion.fb_pixel_purchase",
    }
)
_CART_ACTION_TYPES = frozenset(
    {
        "add_to_cart",
        "omni_add_to_cart",
        "offsite_conversion.fb_pixel_add_to_cart",
    }
)


def _to_decimal(val: Any, default: Decimal = Decimal("0.00")) -> Decimal:
    if val is None or val == "":
        return default
    try:
        return Decimal(str(val)).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError):
        return default


def _to_int(val: Any, default: int = 0) -> int:
    if val is None or val == "":
        return default
    try:
        return int(float(val))
    except (TypeError, ValueError):
        return default


def _parse_meta_date(val: Any) -> date | None:
    if not val:
        return None
    text = str(val).strip()
    if len(text) >= 10:
        try:
            return date.fromisoformat(text[:10])
        except ValueError:
            pass
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).date()
    except ValueError:
        return None


def _normalize_status(status: Any, effective_status: Any = None) -> str:
    raw = str(effective_status or status or "paused").strip().upper()
    mapping = {
        "ACTIVE": "active",
        "PAUSED": "paused",
        "CAMPAIGN_PAUSED": "paused",
        "ADSET_PAUSED": "paused",
        "COMPLETED": "completed",
        "ARCHIVED": "archived",
        "DELETED": "archived",
    }
    return mapping.get(raw, "paused")


def summarize_targeting(targeting: Any) -> str:
    """Create a concise human-readable summary from Meta's nested targeting object."""
    if not isinstance(targeting, dict) or not targeting:
        return "Standard Meta Audience"

    parts: list[str] = []
    age_min = targeting.get("age_min")
    age_max = targeting.get("age_max")
    if age_min or age_max:
        parts.append(f"Age {age_min or 18}-{age_max or 65}")

    geo = targeting.get("geo_locations")
    if isinstance(geo, dict):
        countries = geo.get("countries")
        if isinstance(countries, list) and countries:
            parts.append("Countries: " + ",".join(str(c) for c in countries[:5]))

    custom_audiences = targeting.get("custom_audiences")
    if isinstance(custom_audiences, list) and custom_audiences:
        parts.append(f"{len(custom_audiences)} Custom Audience(s)")

    return "; ".join(parts) if parts else "Custom Meta Targeting"


def normalize_campaign(
    raw: dict[str, Any],
    ad_account_id: str,
    currency: str | None = None,
    fallback_date: date | None = None,
) -> dict[str, Any]:
    """Normalize a Meta campaign payload into DB-ready fields."""
    ext_id = str(raw["id"])
    start_dt = _parse_meta_date(raw.get("start_time")) or fallback_date or date.today()
    end_dt = _parse_meta_date(raw.get("stop_time"))
    if end_dt is not None and end_dt < start_dt:
        end_dt = None

    return {
        "external_campaign_id": ext_id,
        "campaign_name": str(raw.get("name") or f"Meta Campaign {ext_id}")[:200],
        "ad_account_id": ad_account_id,
        "status": _normalize_status(raw.get("status"), raw.get("effective_status")),
        "effective_status": str(raw.get("effective_status") or raw.get("status") or "")[:50] or None,
        "objective": str(raw.get("objective") or "UNKNOWN")[:120],
        "currency": currency,
        "start_date": start_dt,
        "end_date": end_dt,
    }


def normalize_ad_set(raw: dict[str, Any]) -> dict[str, Any]:
    """Normalize a Meta ad set payload (converting minor-unit budgets to major currency)."""
    ext_id = str(raw["id"])
    # Meta returns budgets in minor units (e.g. paise/cents)
    daily_minor = _to_decimal(raw.get("daily_budget"), Decimal("0.00"))
    lifetime_minor = (
        _to_decimal(raw.get("lifetime_budget"), Decimal("0.00"))
        if raw.get("lifetime_budget") is not None
        else None
    )
    daily_budget = (daily_minor / Decimal("100")).quantize(Decimal("0.01"))
    lifetime_budget = (
        (lifetime_minor / Decimal("100")).quantize(Decimal("0.01"))
        if lifetime_minor is not None
        else None
    )

    return {
        "external_ad_set_id": ext_id,
        "external_campaign_id": str(raw["campaign_id"]),
        "ad_set_name": str(raw.get("name") or f"Meta AdSet {ext_id}")[:200],
        "targeting_summary": summarize_targeting(raw.get("targeting")),
        "daily_budget": daily_budget,
        "lifetime_budget": lifetime_budget,
        "status": _normalize_status(raw.get("status")),
    }


def _extract_action_map(items: Any) -> dict[str, Decimal]:
    """Aggregate Meta's list of {action_type, value} dicts into a mapping."""
    result: dict[str, Decimal] = {}
    if not isinstance(items, list):
        return result
    for entry in items:
        if not isinstance(entry, dict):
            continue
        action_type = str(entry.get("action_type") or "").strip()
        if not action_type:
            continue
        val = _to_decimal(entry.get("value"), Decimal("0.00"))
        result[action_type] = result.get(action_type, Decimal("0.00")) + val
    return result


def normalize_insight_row(
    raw: dict[str, Any],
    conversion_action_types: set[str],
    currency: str | None = None,
) -> dict[str, Any]:
    """
    Normalize a single Meta Insights daily row.

    Distinguishes leads, purchases, add-to-cart, link clicks, and configured
    conversion events instead of blindly summing all Meta action types.
    """
    spend_date = _parse_meta_date(raw.get("date_start"))
    if spend_date is None:
        raise ValueError("Insight row is missing valid 'date_start'.")

    amount_spent = max(Decimal("0.00"), _to_decimal(raw.get("spend")))
    impressions = max(0, _to_int(raw.get("impressions")))
    reach = max(0, _to_int(raw.get("reach"))) if raw.get("reach") is not None else None
    clicks = min(impressions, max(0, _to_int(raw.get("clicks"))))

    actions_map = _extract_action_map(raw.get("actions"))
    action_values_map = _extract_action_map(raw.get("action_values"))

    link_clicks_raw = raw.get("inline_link_clicks")
    if link_clicks_raw is not None:
        link_clicks = max(0, _to_int(link_clicks_raw))
    elif "link_click" in actions_map:
        link_clicks = max(0, int(actions_map["link_click"]))
    else:
        link_clicks = None

    leads = sum(int(actions_map.get(k, 0)) for k in _LEAD_ACTION_TYPES)
    purchases = sum(int(actions_map.get(k, 0)) for k in _PURCHASE_ACTION_TYPES)
    add_to_cart = sum(int(actions_map.get(k, 0)) for k in _CART_ACTION_TYPES)

    conversions = sum(int(actions_map.get(k, 0)) for k in conversion_action_types)
    revenue = sum(
        (action_values_map.get(k, Decimal("0.00")) for k in _PURCHASE_ACTION_TYPES),
        Decimal("0.00"),
    ).quantize(Decimal("0.01"))

    frequency = (
        Decimal(str(raw["frequency"])).quantize(Decimal("0.0001"))
        if raw.get("frequency") is not None
        else None
    )

    return {
        "external_campaign_id": str(raw["campaign_id"]),
        "external_ad_set_id": str(raw["adset_id"]) if raw.get("adset_id") else None,
        "spend_date": spend_date,
        "amount_spent": amount_spent,
        "impressions": impressions,
        "reach": reach,
        "clicks": clicks,
        "link_clicks": link_clicks,
        "frequency": frequency,
        "conversions": max(0, conversions),
        "leads": leads,
        "purchases": purchases,
        "add_to_cart": add_to_cart,
        "revenue": max(Decimal("0.00"), revenue),
        "currency": currency,
        "action_breakdown": {
            "actions": {k: float(v) for k, v in actions_map.items()},
            "action_values": {k: float(v) for k, v in action_values_map.items()},
            "leads": leads,
            "purchases": purchases,
            "add_to_cart": add_to_cart,
        },
    }
