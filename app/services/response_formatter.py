"""Human-readable WhatsApp response formatter for SQL query results."""

from typing import Any

from app.core.config import Settings, get_settings
from app.schemas.analytics import QueryExecutionResult
from app.schemas.query import SQLGenerationResult


def _format_currency(value: Any, symbol: str) -> str:
    """Format a numeric value with currency symbol and grouping."""
    if value is None:
        return "N/A"
    try:
        num = float(value)
    except (TypeError, ValueError):
        return str(value)
    if num.is_integer():
        return f"{symbol}{int(num):,}"
    return f"{symbol}{num:,.2f}"


def _format_int(value: Any) -> str:
    """Format an integer metric with thousands separators."""
    if value is None:
        return "0"
    try:
        return f"{int(round(float(value))):,}"
    except (TypeError, ValueError):
        return str(value)


def _is_currency_col(col_name: str) -> bool:
    c = col_name.lower()
    return any(k in c for k in ("spend", "spent", "revenue", "cpc", "cpa", "budget", "cost", "amount"))


def _is_percent_col(col_name: str) -> bool:
    c = col_name.lower()
    return "ctr" in c or "rate" in c or "pct" in c or "percent" in c


def _format_metric_value(col_name: str, value: Any, symbol: str) -> str:
    """Format a single column value based on its semantic name."""
    if value is None:
        return "N/A"
    c = col_name.lower()
    if _is_currency_col(c):
        return _format_currency(value, symbol)
    if _is_percent_col(c):
        return f"{float(value):.2f}%"
    if "roas" in c:
        return f"{float(value):.2f}x"
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if float(value).is_integer():
            return _format_int(value)
        return f"{float(value):,.2f}"
    return str(value)


_ACRONYM_LABELS = {
    "cpc": "CPC",
    "cpa": "CPA",
    "ctr": "CTR",
    "ctr_pct": "CTR",
    "ctr_percent": "CTR",
    "roas": "ROAS",
    "conversion_rate_pct": "Conversion Rate",
    "conversion_rate_percent": "Conversion Rate",
}


def _human_label(col_name: str) -> str:
    normalized = col_name.strip().lower()
    if normalized in _ACRONYM_LABELS:
        return _ACRONYM_LABELS[normalized]
    words = normalized.replace("_", " ").split()
    return " ".join(
        _ACRONYM_LABELS.get(w, w.capitalize())
        for w in words
    )


_INTENT_TITLES = {
    "total_spend": "Marketing Spend Report",
    "top_campaigns": "Top Campaigns",
    "top_campaign": "Top Campaign",
    "highest_spend": "Highest Spending Campaign",
    "campaign_cpc": "Campaign CPC Report",
    "platform_comparison": "Platform Spend Comparison",
    "daily_trend": "Daily Spend Trend",
    "zero_conversions": "Campaigns with Zero Conversions",
    "roas_ranking": "Campaign ROAS Ranking",
    "cpa_summary": "Cost Per Acquisition (CPA) Report",
}


def _clean_title(gen_result: SQLGenerationResult, default_title: str) -> str:
    """Return a concise WhatsApp report title matching the actual metric/intent."""
    metric = (gen_result.metric or "").strip()
    intent = (gen_result.intent or "").strip().lower()
    if metric and intent not in {"top_campaigns", "top_campaign", "highest_spend", "platform_comparison", "daily_trend", "zero_conversions", "roas_ranking"}:
        clean_m = _human_label(metric)
        return clean_m if clean_m.lower().endswith("report") else f"{clean_m} Report"
    if intent in _INTENT_TITLES:
        return _INTENT_TITLES[intent]
    if metric:
        return f"{_human_label(metric)} Report"
    return default_title


def _format_period(date_range: str) -> str:
    if "_" in date_range and " " not in date_range:
        return date_range.replace("_", " ").title()
    return date_range


_ADDITIVE_COLS = (
    "spend",
    "spent",
    "revenue",
    "clicks",
    "impressions",
    "conversions",
    "purchases",
    "leads",
    "add_to_cart",
    "reach",
)


def _is_additive_col(col_name: str) -> bool:
    c = col_name.lower()
    if any(r in c for r in ("cpc", "cpa", "ctr", "roas", "rate", "pct", "percent", "frequency")):
        return False
    return any(k in c for k in _ADDITIVE_COLS)


class ResponseFormatter:
    """Formats validated SQL results into concise, WhatsApp-ready messages."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    def format_result(
        self,
        gen_result: SQLGenerationResult,
        exec_result: QueryExecutionResult,
        data_source: str | None = None,
        last_synced_at: str | None = None,
    ) -> str:
        """Convert SQLGenerationResult and QueryExecutionResult into readable text."""
        symbol = self.settings.currency_symbol

        if gen_result.clarification_required:
            return gen_result.clarification_question or (
                "Could you please clarify your question (for example, the specific year, date range, or campaign name)?"
            )

        if exec_result.row_count == 0 or (
            exec_result.row_count == 1
            and all(v is None for v in exec_result.rows[0].values())
        ):
            date_info = (
                f" for {gen_result.date_range}"
                if gen_result.date_range and gen_result.date_range.lower() != "all time"
                else ""
            )
            return f"No matching campaign or marketing data was found{date_info}."

        rows = exec_result.rows

        # Single-row summary (e.g., today's spend, average CPC, total CPA)
        if len(rows) == 1:
            return self._format_single_row(gen_result, rows[0], symbol)
        # Platform comparison (2+ platforms with spend)
        if (
            gen_result.intent == "platform_comparison"
            or (len(rows) >= 2 and "platform_name" in rows[0] and any("spend" in k for k in rows[0]))
        ):
            return self._format_platform_comparison(gen_result, rows, symbol)
        # Multi-row list / ranking / daily trend
        return self._format_multi_row(gen_result, rows, symbol, exec_result.truncated)

    def _format_single_row(
        self,
        gen_result: SQLGenerationResult,
        row: dict[str, Any],
        symbol: str,
    ) -> str:
        title = _clean_title(gen_result, "Marketing Analytics Report")
        lines = [title]
        if gen_result.date_range:
            lines.append(f"Period: {_format_period(gen_result.date_range)}")
        lines.append("")

        for col, val in row.items():
            lines.append(f"{_human_label(col)}: {_format_metric_value(col, val, symbol)}")
        return "\n".join(lines)

    def _format_platform_comparison(
        self,
        gen_result: SQLGenerationResult,
        rows: list[dict[str, Any]],
        symbol: str,
    ) -> str:
        lines = ["Platform Spend Comparison"]
        if gen_result.date_range:
            lines.append(f"Period: {_format_period(gen_result.date_range)}")
        lines.append("")

        spend_col = next((k for k in rows[0] if "spend" in k.lower()), None)
        total_spend = 0.0
        entries: list[tuple[str, float]] = []

        for row in rows:
            pname = str(row.get("platform_name", "Unknown"))
            if spend_col:
                val = float(row.get(spend_col) or 0.0)
                total_spend += val
                entries.append((pname, val))
                lines.append(f"{pname}: {_format_currency(val, symbol)}")
            else:
                details = ", ".join(
                    f"{_human_label(k)}: {_format_metric_value(k, v, symbol)}"
                    for k, v in row.items()
                    if k != "platform_name"
                )
                lines.append(f"{pname} — {details}")

        if spend_col and entries:
            lines.append("")
            lines.append(f"Total: {_format_currency(total_spend, symbol)}")
            if len(entries) == 2:
                (p1, v1), (p2, v2) = entries
                diff = abs(v1 - v2)
                if diff > 0:
                    leader = p1 if v1 > v2 else p2
                    other = p2 if v1 > v2 else p1
                    lines.append(f"{leader} spent {_format_currency(diff, symbol)} more than {other}.")

        return "\n".join(lines)

    def _format_multi_row(
        self,
        gen_result: SQLGenerationResult,
        rows: list[dict[str, Any]],
        symbol: str,
        truncated: bool,
    ) -> str:
        header = _clean_title(gen_result, "Marketing Analytics Results")
        lines = [header]
        if gen_result.date_range:
            lines.append(f"Period: {_format_period(gen_result.date_range)}")
        lines.append("")

        cols = list(rows[0].keys())
        label_col = cols[0]
        value_cols = cols[1:]

        for idx, row in enumerate(rows, start=1):
            label_val = row.get(label_col)
            if not value_cols:
                lines.append(f"{idx}. {label_val}")
            elif len(value_cols) == 1:
                vcol = value_cols[0]
                formatted = _format_metric_value(vcol, row.get(vcol), symbol)
                unit_label = _human_label(vcol).lower().replace("total ", "")
                lines.append(f"{idx}. {label_val} — {formatted} {unit_label}")
            else:
                parts = [
                    f"{_human_label(vc)}: {_format_metric_value(vc, row.get(vc), symbol)}"
                    for vc in value_cols
                ]
                lines.append(f"{idx}. {label_val} — " + " | ".join(parts))

        if truncated:
            lines.append("")
            lines.append(f"(Showing top {len(rows)} rows)")

        # Append Total summary for additive metric columns
        additive_cols = [vc for vc in value_cols if _is_additive_col(vc)]
        if additive_cols:
            lines.append("")
            if len(additive_cols) == 1:
                col = additive_cols[0]
                total_val = sum(float(r.get(col) or 0) for r in rows)
                lines.append(f"Total {_human_label(col).replace('Total ', '')}: {_format_metric_value(col, total_val, symbol)}")
            else:
                totals_str = " | ".join(
                    f"{_human_label(col)}: {_format_metric_value(col, sum(float(r.get(col) or 0) for r in rows), symbol)}"
                    for col in additive_cols
                )
                lines.append(f"Totals — {totals_str}")

        return "\n".join(lines)
