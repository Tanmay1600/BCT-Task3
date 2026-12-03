"""Natural-language-to-SQL prompt builder and orchestrator."""

from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.logging import get_logger
from app.database.models import Campaign, Platform
from app.schemas.query import SQLGenerationResult
from app.services.groq_service import GroqService
from app.utils.date_parser import get_business_today, resolve_date_range

logger = get_logger(__name__)


SCHEMA_DESCRIPTION = """
PostgreSQL Database Schema (marketing_analytics):

1. platforms
   - platform_id (INTEGER, PK)
   - platform_name (VARCHAR(100), UNIQUE) -- e.g. 'Meta', 'Google', 'LinkedIn', 'YouTube'
   - created_at (TIMESTAMPTZ)

2. campaigns
   - campaign_id (INTEGER, PK)
   - campaign_name (VARCHAR(200))
   - platform_id (INTEGER, FK -> platforms.platform_id)
   - data_source (VARCHAR(20)) -- 'SYNTHETIC' or 'LIVE_META'
   - external_campaign_id (VARCHAR(100), NULLABLE)
   - status (VARCHAR(30)) -- 'active', 'paused', 'completed', 'archived'
   - objective (VARCHAR(120))
   - currency (VARCHAR(10), NULLABLE)
   - start_date (DATE)
   - end_date (DATE, NULLABLE)
   - created_at (TIMESTAMPTZ)

3. ad_sets
   - ad_set_id (INTEGER, PK)
   - campaign_id (INTEGER, FK -> campaigns.campaign_id)
   - data_source (VARCHAR(20)) -- 'SYNTHETIC' or 'LIVE_META'
   - external_ad_set_id (VARCHAR(100), NULLABLE)
   - ad_set_name (VARCHAR(200))
   - targeting_summary (TEXT)
   - daily_budget (NUMERIC(12, 2))
   - lifetime_budget (NUMERIC(12, 2), NULLABLE)
   - status (VARCHAR(30), NULLABLE)
   - created_at (TIMESTAMPTZ)

4. daily_spends
   - spend_id (INTEGER, PK)
   - campaign_id (INTEGER, FK -> campaigns.campaign_id)
   - ad_set_id (INTEGER, NULLABLE FK -> ad_sets.ad_set_id)
   - data_source (VARCHAR(20)) -- 'SYNTHETIC' or 'LIVE_META'
   - spend_date (DATE)
   - amount_spent (NUMERIC(14, 2))
   - impressions (BIGINT)
   - reach (BIGINT, NULLABLE)
   - clicks (INTEGER)
   - link_clicks (INTEGER, NULLABLE)
   - frequency (NUMERIC(10, 4), NULLABLE)
   - conversions (INTEGER)
   - leads (INTEGER, NULLABLE)
   - purchases (INTEGER, NULLABLE)
   - add_to_cart (INTEGER, NULLABLE)
   - revenue (NUMERIC(14, 2))
   - currency (VARCHAR(10), NULLABLE)
   - created_at (TIMESTAMPTZ)
""".strip()


BUSINESS_DEFINITIONS = """
Business Metric Definitions (ALWAYS use aggregate ratios, NEVER average daily ratios):
- Total Spend = COALESCE(SUM(ds.amount_spent), 0)
- Total Impressions = COALESCE(SUM(ds.impressions), 0)
- Total Reach = COALESCE(SUM(ds.reach), 0)
- Total Clicks = COALESCE(SUM(ds.clicks), 0)
- Total Link Clicks = COALESCE(SUM(ds.link_clicks), 0)
- Total Conversions = COALESCE(SUM(ds.conversions), 0)
- Total Purchases = COALESCE(SUM(ds.purchases), 0)
- Total Leads = COALESCE(SUM(ds.leads), 0)
- Total Add to Cart = COALESCE(SUM(ds.add_to_cart), 0)
- Total Revenue = COALESCE(SUM(ds.revenue), 0)
- CPC = ROUND(SUM(ds.amount_spent)::numeric / NULLIF(SUM(ds.clicks), 0), 2)
- CPA = ROUND(SUM(ds.amount_spent)::numeric / NULLIF(SUM(ds.conversions), 0), 2)
- Cost Per Purchase = ROUND(SUM(ds.amount_spent)::numeric / NULLIF(SUM(ds.purchases), 0), 2)
- Cost Per Lead = ROUND(SUM(ds.amount_spent)::numeric / NULLIF(SUM(ds.leads), 0), 2)
- CTR (%) = ROUND((SUM(ds.clicks)::numeric / NULLIF(SUM(ds.impressions), 0)) * 100, 2)
- Conversion Rate (%) = ROUND((SUM(ds.conversions)::numeric / NULLIF(SUM(ds.clicks), 0)) * 100, 2)
- ROAS = ROUND(SUM(ds.revenue)::numeric / NULLIF(SUM(ds.amount_spent), 0), 2)
""".strip()


class NLToSQLService:
    """Converts natural-language marketing questions into validated SQLGenerationResult."""

    def __init__(
        self,
        groq_service: GroqService | None = None,
        settings: Settings | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.groq_service = groq_service or GroqService(settings=self.settings)

    def build_system_prompt(
        self,
        reference_date: date | None = None,
        platforms: list[str] | None = None,
        campaigns: list[str] | None = None,
        data_source: str = "SYNTHETIC",
    ) -> str:
        """Construct the system prompt with schema, metric formulas, and date context."""
        today = reference_date or get_business_today(self.settings.app_timezone)
        yesterday = today - timedelta(days=1)
        this_week_start = today - timedelta(days=today.weekday())
        last_week_end = this_week_start - timedelta(days=1)
        last_week_start = this_week_start - timedelta(days=7)
        this_month_start = today.replace(day=1)
        last_month_end = this_month_start - timedelta(days=1)
        last_month_start = last_month_end.replace(day=1)
        last_7_start = today - timedelta(days=6)
        last_30_start = today - timedelta(days=29)

        platform_list = ", ".join(platforms) if platforms else "Meta, Google, LinkedIn, YouTube"
        campaign_list = ", ".join(campaigns) if campaigns else "(query campaigns table dynamically)"

        return f"""You are a senior PostgreSQL marketing analytics SQL generator.
Your job is to translate natural-language questions about advertising spend and performance into a single safe, parameterized PostgreSQL SELECT query.

{SCHEMA_DESCRIPTION}

{BUSINESS_DEFINITIONS}

Reference Date Context (Timezone: {self.settings.app_timezone}, Currency: {self.settings.currency}):
- today: {today.isoformat()}
- yesterday: {yesterday.isoformat()}
- this_week (calendar week Mon..today): {this_week_start.isoformat()} to {today.isoformat()}
- last_week (previous calendar week Mon..Sun): {last_week_start.isoformat()} to {last_week_end.isoformat()}
- this_month: {this_month_start.isoformat()} to {today.isoformat()}
- last_month: {last_month_start.isoformat()} to {last_month_end.isoformat()}
- last_7_days (rolling 7 days): {last_7_start.isoformat()} to {today.isoformat()}
- last_30_days (rolling 30 days): {last_30_start.isoformat()} to {today.isoformat()}
- For ANY "last N days" / "past N days" (e.g., last 2 days, last 5 days, last 50 days): start_date = today - (N - 1) days, end_date = today.

Known Platforms: {platform_list}
Known Campaigns ({data_source}): {campaign_list}
Active Data Source: {data_source}

Rules:
1. Output ONLY valid JSON matching this exact schema:
   {{
     "intent": "string (e.g. total_spend, total_purchases, total_leads, total_clicks, top_campaigns, campaign_cpc, platform_comparison, daily_trend, zero_conversions, roas_ranking, cpa_summary, clarification)",
     "sql_query": "string or null (PostgreSQL SELECT query using named :param placeholders)",
     "query_parameters": {{"data_source": "{data_source}", "param_name": "value"}},
     "date_range": "string describing the date range or 'All Time'",
     "metric": "string describing primary metric",
     "explanation": "brief explanation of the query",
     "clarification_required": false,
     "clarification_question": "string or null"
   }}
2. ONLY generate a single SELECT statement (no INSERT, UPDATE, DELETE, DROP, ALTER, or multiple statements). Do NOT prefix table names with a database or schema name (use `platforms`, `campaigns`, `ad_sets`, `daily_spends` directly).
3. MANDATORY DATA SOURCE ISOLATION: Every query referencing `campaigns`, `ad_sets`, or `daily_spends` MUST filter by `data_source = :data_source` (for example `ds.data_source = :data_source` and/or `c.data_source = :data_source`) and include `"data_source": "{data_source}"` in `query_parameters`. Never mix SYNTHETIC and LIVE_META rows.
4. Use named SQLAlchemy bind parameters like :data_source, :start_date, :end_date, :campaign_name, :platform_name, :limit_val. Put all literal values in query_parameters.
5. For campaign or platform name filters, use case-insensitive matching such as `LOWER(c.campaign_name) LIKE LOWER(:campaign_pattern)` or `LOWER(p.platform_name) = LOWER(:platform_name)`.
6. Set "clarification_required": true when the user asks a month WITHOUT a year (e.g., "in July"), an ambiguous entity, or an open-ended ranking like "top performing campaigns" without a metric (ask which metric—such as spend, purchases, conversions, or ROAS—and optional date range). If the user already specified a metric (e.g., "top campaigns by spend") without a date range, default to All Time. When the input includes "(User clarified: ...)" or "(Context from previous query: ...)", combine the original intent with the clarified value and generate the SQL immediately without asking again.
7. Never fabricate numbers or answer without SQL when data is requested.
8. Select ONLY the exact metric(s) and grouping dimension(s) explicitly requested by the user. Do NOT add unrequested extra columns. When the user asks for a campaign list or campaign-wise breakdown (e.g., "campaign-wise <metric>", "<metric> by campaign", "all campaigns"), filter by `c.status = 'active'` by default (unless the user explicitly asks for `paused`, `completed`, `archived`, or `including paused` / `all statuses`) and use `LEFT JOIN daily_spends ds ON ds.campaign_id = c.campaign_id AND ds.data_source = :data_source` (with date filter inside the `LEFT JOIN` `ON` clause and `WHERE c.data_source = :data_source AND c.status = 'active'`) and `GROUP BY c.campaign_name`, so all active campaigns (including 0-value ones) are shown cleanly. For overall account totals (e.g., "total spend last 30 days"), aggregate across all `daily_spends` in the date range without filtering by campaign status.
9. When filtering by a specific campaign or platform name (not a full list), add `HAVING COUNT(*) > 0` (and do not mask missing matches with `COALESCE(..., 0)`) so that a non-existent campaign or platform returns 0 rows instead of ₹0.
10. Always use `NULLS LAST` when sorting descending by a ratio or nullable metric (e.g., `ORDER BY roas DESC NULLS LAST`, `ORDER BY cpc DESC NULLS LAST`).
11. For period-over-period comparisons (e.g. this week vs last week), use conditional `SUM(CASE WHEN ds.spend_date BETWEEN ... THEN ... ELSE 0 END)` in a single query. For daily trends, `GROUP BY ds.spend_date ORDER BY ds.spend_date ASC`. For ad-set queries, join `ad_sets a ON a.ad_set_id = ds.ad_set_id AND a.data_source = :data_source`. For zero-conversion campaigns, use `LEFT JOIN daily_spends` with `HAVING COALESCE(SUM(ds.conversions), 0) = 0`.
"""

    @staticmethod
    def fetch_metadata_context(
        session: Session | None,
        data_source: str = "SYNTHETIC",
    ) -> tuple[list[str], list[str]]:
        """Fetch current platform and campaign names from DB for prompt grounding."""
        if session is None:
            return [], []
        try:
            platforms = list(session.scalars(select(Platform.platform_name).order_by(Platform.platform_name)))
            campaigns = list(
                session.scalars(
                    select(Campaign.campaign_name)
                    .where(Campaign.data_source == data_source)
                    .order_by(Campaign.campaign_name)
                )
            )
            return platforms, campaigns
        except Exception as exc:
            logger.warning("Could not fetch metadata context for prompt: %s", exc)
            return [], []

    def convert(
        self,
        question: str,
        session: Session | None = None,
        reference_date: date | None = None,
        data_source: str = "SYNTHETIC",
    ) -> SQLGenerationResult:
        """Translate a natural-language question into structured SQLGenerationResult."""
        platforms, campaigns = self.fetch_metadata_context(session, data_source=data_source)
        system_prompt = self.build_system_prompt(
            reference_date=reference_date,
            platforms=platforms,
            campaigns=campaigns,
            data_source=data_source,
        )
        resolved_date = resolve_date_range(
            question,
            today=reference_date,
            tz_name=self.settings.app_timezone,
        )
        prompt_question = question
        if not resolved_date.ambiguous and resolved_date.start_date and resolved_date.end_date:
            prompt_question = (
                f"{question}\n[Resolved Date Hint: {resolved_date.label} = "
                f"{resolved_date.start_date.isoformat()} to {resolved_date.end_date.isoformat()}]"
            )
        return self.groq_service.generate_structured_sql(
            system_prompt=system_prompt,
            user_question=prompt_question,
        )
