"""Application configuration loaded from environment variables."""

from functools import lru_cache
from zoneinfo import ZoneInfo

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Typed application settings driven by environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Application
    app_name: str = "WhatsApp Marketing Analytics Bot"
    app_env: str = Field(default="development", validation_alias=AliasChoices("APP_ENV"))
    app_timezone: str = Field(default="Asia/Kolkata", validation_alias=AliasChoices("APP_TIMEZONE"))
    currency: str = Field(default="INR", validation_alias=AliasChoices("CURRENCY"))
    log_level: str = Field(default="INFO", validation_alias=AliasChoices("LOG_LEVEL"))
    backend_base_url: str = Field(
        default="http://localhost:8000/api",
        validation_alias=AliasChoices("BACKEND_BASE_URL"),
    )

    # Database
    database_url: str = Field(
        default="",
        validation_alias=AliasChoices("DATABASE_URL"),
    )
    sql_query_timeout_seconds: int = Field(
        default=10,
        ge=1,
        le=60,
        validation_alias=AliasChoices("SQL_QUERY_TIMEOUT_SECONDS"),
    )
    sql_max_rows: int = Field(
        default=100,
        ge=1,
        le=1000,
        validation_alias=AliasChoices("SQL_MAX_ROWS"),
    )

    # Groq LLM
    groq_api_key: str = Field(
        default="",
        validation_alias=AliasChoices("GROQ_API_KEY"),
    )
    groq_model: str = Field(
        default="openai/gpt-oss-20b",
        validation_alias=AliasChoices("GROQ_MODEL"),
    )
    groq_fallback_model: str = Field(
        default="qwen/qwen3.8-27b",
        validation_alias=AliasChoices("GROQ_FALLBACK_MODEL"),
    )

    # Meta WhatsApp Cloud API (reuses existing .env names, also accepts META_* aliases)
    meta_app_id: str = Field(
        default="",
        validation_alias=AliasChoices("APP_ID", "META_APP_ID"),
    )
    meta_app_secret: str = Field(
        default="",
        validation_alias=AliasChoices("APP_SECRET", "META_APP_SECRET"),
    )
    meta_phone_number_id: str = Field(
        default="",
        validation_alias=AliasChoices("PHONE_NUMBER_ID", "META_PHONE_NUMBER_ID"),
    )
    meta_access_token: str = Field(
        default="",
        validation_alias=AliasChoices("ACCESS_TOKEN", "META_ACCESS_TOKEN"),
    )
    meta_waba_id: str = Field(
        default="",
        validation_alias=AliasChoices(
            "WHATSAPP_BUSINESS_ACCOUNT_ID",
            "META_WHATSAPP_BUSINESS_ACCOUNT_ID",
        ),
    )
    meta_verify_token: str = Field(
        default="",
        validation_alias=AliasChoices("VERIFY_TOKEN", "META_VERIFY_TOKEN"),
    )
    meta_api_version: str = Field(
        default="v21.0",
        validation_alias=AliasChoices("META_API_VERSION"),
    )
    test_number: str = Field(
        default="",
        validation_alias=AliasChoices("TEST_NUMBER"),
    )

    # Meta Marketing API (Examiner-provided advertising data credentials)
    meta_ads_access_token: str = Field(
        default="",
        validation_alias=AliasChoices("META_ADS_ACCESS_TOKEN"),
    )
    meta_ad_account_id: str = Field(
        default="",
        validation_alias=AliasChoices("META_AD_ACCOUNT_ID"),
    )
    meta_sync_lookback_days: int = Field(
        default=60,
        ge=1,
        le=365,
        validation_alias=AliasChoices("META_SYNC_LOOKBACK_DAYS"),
    )
    meta_sync_refresh_days: int = Field(
        default=7,
        ge=1,
        le=90,
        validation_alias=AliasChoices("META_SYNC_REFRESH_DAYS"),
    )
    meta_sync_interval_minutes: int = Field(
        default=5,
        ge=0,
        le=1440,
        validation_alias=AliasChoices("META_SYNC_INTERVAL_MINUTES"),
    )
    default_conversion_action_types: str = Field(
        default="lead,purchase,omni_purchase,offsite_conversion.fb_pixel_purchase,offsite_conversion.fb_pixel_lead",
        validation_alias=AliasChoices("DEFAULT_CONVERSION_ACTION_TYPES"),
    )

    # Data Source Switching & Endpoint Protection
    active_data_source: str = Field(
        default="SYNTHETIC",
        validation_alias=AliasChoices("ACTIVE_DATA_SOURCE"),
    )
    admin_api_key: str = Field(
        default="",
        validation_alias=AliasChoices("ADMIN_API_KEY"),
    )

    @property
    def timezone(self) -> ZoneInfo:
        """Return configured ZoneInfo instance."""
        return ZoneInfo(self.app_timezone)

    @property
    def currency_symbol(self) -> str:
        """Return display symbol for configured currency."""
        symbols = {
            "INR": "₹",
            "USD": "$",
            "EUR": "€",
            "GBP": "£",
        }
        return symbols.get(self.currency.upper(), f"{self.currency.upper()} ")

    @property
    def is_groq_configured(self) -> bool:
        """Return True if Groq API key is present."""
        return bool(self.groq_api_key.strip())

    @property
    def is_meta_configured(self) -> bool:
        """Return True if Meta WhatsApp Cloud API credentials are present."""
        return bool(self.meta_access_token.strip() and self.meta_phone_number_id.strip())

    @property
    def is_database_configured(self) -> bool:
        """Return True if DATABASE_URL is configured."""
        return bool(self.database_url.strip())

    @property
    def is_meta_ads_configured(self) -> bool:
        """Return True if Meta Marketing API credentials are present."""
        return bool(self.meta_ads_access_token.strip() and self.meta_ad_account_id.strip())

    @property
    def normalized_ad_account_id(self) -> str:
        """Return ad account ID normalized with 'act_' prefix."""
        raw = self.meta_ad_account_id.strip()
        if not raw:
            return ""
        return raw if raw.startswith("act_") else f"act_{raw}"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached Settings instance."""
    return Settings()
