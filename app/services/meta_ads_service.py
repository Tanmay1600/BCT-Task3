"""Official Meta Marketing API client for retrieving ad account, campaigns, ad sets, and insights."""

import asyncio
from datetime import date
from typing import Any

import httpx

from app.core.config import Settings, get_settings
from app.core.logging import get_logger

logger = get_logger(__name__)


class MetaAdsAPIError(RuntimeError):
    """Raised when a Meta Marketing API call fails."""

    def __init__(
        self,
        message: str,
        status_code: int | None = None,
        error_code: int | None = None,
        is_token_error: bool = False,
        is_permission_error: bool = False,
        is_rate_limit: bool = False,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.error_code = error_code
        self.is_token_error = is_token_error
        self.is_permission_error = is_permission_error
        self.is_rate_limit = is_rate_limit


class MetaAdsService:
    """Async client for Meta Marketing Graph API (uses META_ADS_ACCESS_TOKEN only)."""

    def __init__(
        self,
        settings: Settings | None = None,
        http_client: httpx.AsyncClient | None = None,
        max_retries: int = 3,
    ) -> None:
        self.settings = settings or get_settings()
        self._http_client = http_client
        self.max_retries = max_retries

    @property
    def base_url(self) -> str:
        return f"https://graph.facebook.com/{self.settings.meta_api_version}"

    @property
    def ad_account_id(self) -> str:
        return self.settings.normalized_ad_account_id

    def _ensure_configured(self) -> None:
        if not self.settings.is_meta_ads_configured:
            raise MetaAdsAPIError(
                "Meta Marketing API credentials (META_ADS_ACCESS_TOKEN / META_AD_ACCOUNT_ID) are not configured."
            )

    async def _request_json(
        self,
        url: str,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Execute a GET request against Meta Graph API with bounded retries and error classification."""
        self._ensure_configured()
        headers = {"Authorization": f"Bearer {self.settings.meta_ads_access_token}"}

        last_exc: Exception | None = None
        for attempt in range(1, self.max_retries + 1):
            try:
                if self._http_client is not None:
                    resp = await self._http_client.get(
                        url,
                        params=params,
                        headers=headers,
                        timeout=25.0,
                    )
                else:
                    async with httpx.AsyncClient(timeout=25.0) as client:
                        resp = await client.get(url, params=params, headers=headers)
            except httpx.TimeoutException as exc:
                last_exc = exc
                logger.warning("Meta Marketing API timeout (attempt %d/%d)", attempt, self.max_retries)
                if attempt < self.max_retries:
                    await asyncio.sleep(0.5 * attempt)
                    continue
                raise MetaAdsAPIError("Meta Marketing API request timed out.") from exc
            except httpx.HTTPError as exc:
                last_exc = exc
                logger.warning("Meta Marketing API transport error (attempt %d/%d): %s", attempt, self.max_retries, exc)
                if attempt < self.max_retries:
                    await asyncio.sleep(0.5 * attempt)
                    continue
                raise MetaAdsAPIError(f"Meta Marketing API transport error: {exc}") from exc

            if resp.status_code == 429 or resp.status_code >= 500:
                logger.warning(
                    "Meta Marketing API HTTP %d (attempt %d/%d)",
                    resp.status_code,
                    attempt,
                    self.max_retries,
                )
                if attempt < self.max_retries:
                    await asyncio.sleep(1.0 * attempt)
                    continue
                raise MetaAdsAPIError(
                    f"Meta Marketing API unavailable (HTTP {resp.status_code}).",
                    status_code=resp.status_code,
                    is_rate_limit=(resp.status_code == 429),
                )

            if resp.status_code >= 400:
                self._raise_classified_error(resp)

            data = resp.json()
            if not isinstance(data, dict):
                raise MetaAdsAPIError("Unexpected non-object response from Meta Marketing API.")
            return data

        raise MetaAdsAPIError(f"Meta Marketing API request failed: {last_exc}")

    @staticmethod
    def _raise_classified_error(resp: httpx.Response) -> None:
        """Parse Meta Graph API error payload without exposing tokens."""
        err_msg = f"Meta Marketing API error (HTTP {resp.status_code})"
        err_code: int | None = None
        try:
            err_obj = resp.json().get("error", {})
            if isinstance(err_obj, dict):
                err_code = err_obj.get("code")
                detail = err_obj.get("message")
                if detail:
                    err_msg = f"Meta Marketing API error ({err_code}): {detail}"
        except Exception:
            pass

        is_token_error = resp.status_code == 401 or err_code == 190
        is_permission_error = resp.status_code == 403 or err_code in {10, 200, 294}
        is_rate_limit = err_code in {4, 17, 32, 613}

        raise MetaAdsAPIError(
            err_msg,
            status_code=resp.status_code,
            error_code=err_code,
            is_token_error=is_token_error,
            is_permission_error=is_permission_error,
            is_rate_limit=is_rate_limit,
        )

    async def _paginate(
        self,
        endpoint: str,
        params: dict[str, Any],
    ) -> list[dict[str, Any]]:
        """Fetch all pages from a paginated Meta Graph API edge."""
        results: list[dict[str, Any]] = []
        next_url: str | None = f"{self.base_url}/{endpoint.lstrip('/')}"
        next_params: dict[str, Any] | None = params

        while next_url:
            payload = await self._request_json(next_url, params=next_params)
            page_data = payload.get("data", [])
            if not isinstance(page_data, list):
                raise MetaAdsAPIError("Malformed 'data' array in Meta Marketing API response.")
            results.extend(page_data)

            paging = payload.get("paging", {})
            next_url = paging.get("next") if isinstance(paging, dict) else None
            next_params = None  # paging.next already includes query params

        return results

    async def verify_permissions(self) -> list[str]:
        """Check granted permissions for the Marketing API token if supported."""
        try:
            payload = await self._request_json(f"{self.base_url}/me/permissions")
            perms = payload.get("data", [])
            return [
                p["permission"]
                for p in perms
                if isinstance(p, dict) and p.get("status") == "granted" and "permission" in p
            ]
        except MetaAdsAPIError as exc:
            # System user / certain token types may restrict /me/permissions; account call will still verify access
            logger.info("Could not inspect /me/permissions directly: %s", exc)
            return []

    async def fetch_account_info(self) -> dict[str, Any]:
        """Retrieve advertising account metadata."""
        fields = "id,account_id,name,account_status,currency,timezone_name"
        return await self._request_json(
            f"{self.base_url}/{self.ad_account_id}",
            params={"fields": fields},
        )

    async def fetch_campaigns(self) -> list[dict[str, Any]]:
        """Retrieve all campaigns for the configured ad account."""
        fields = "id,name,objective,status,effective_status,start_time,stop_time"
        return await self._paginate(
            f"{self.ad_account_id}/campaigns",
            params={"fields": fields, "limit": 200},
        )

    async def fetch_ad_sets(self) -> list[dict[str, Any]]:
        """Retrieve all ad sets for the configured ad account."""
        fields = "id,name,campaign_id,daily_budget,lifetime_budget,status,targeting"
        return await self._paginate(
            f"{self.ad_account_id}/adsets",
            params={"fields": fields, "limit": 200},
        )

    async def fetch_daily_insights(
        self,
        start_date: date,
        end_date: date,
        level: str = "adset",
    ) -> list[dict[str, Any]]:
        """Retrieve daily insights for [start_date, end_date] at the specified reporting level."""
        fields = (
            "campaign_id,campaign_name,adset_id,adset_name,"
            "date_start,date_stop,spend,impressions,reach,clicks,"
            "inline_link_clicks,cpc,cpm,ctr,frequency,actions,action_values"
        )
        time_range = f'{{"since":"{start_date.isoformat()}","until":"{end_date.isoformat()}"}}'
        return await self._paginate(
            f"{self.ad_account_id}/insights",
            params={
                "level": level,
                "time_increment": 1,
                "time_range": time_range,
                "fields": fields,
                "limit": 500,
            },
        )
