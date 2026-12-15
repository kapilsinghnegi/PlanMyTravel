from functools import lru_cache
from urllib.parse import urlparse

from pydantic import AliasChoices, Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL, make_url


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
        populate_by_name=True,
    )

    app_name: str = "PlanMyTravel API"
    app_env: str = "development"
    debug: bool = False
    api_v1_prefix: str = "/api/v1"

    database_url: str = ""
    direct_database_url: str = ""

    llm_provider: str = "groq"
    groq_api_key: SecretStr = SecretStr("")
    groq_model: str = "openai/gpt-oss-120b"
    groq_request_token_budget: int = Field(default=8000, ge=512, le=200_000)
    llm_temperature: float = 0.2
    llm_max_retries: int = 1
    llm_timeout: float = 30.0
    llm_max_completion_tokens: int = 2048
    llm_reasoning_effort: str = "low"
    llm_input_cost_per_million: float | None = Field(default=None, ge=0)
    llm_output_cost_per_million: float | None = Field(default=None, ge=0)

    # Independent fallback provider (OpenAI-compatible chat completions).
    fallback_llm_provider: str = ""
    fallback_llm_api_key: SecretStr = SecretStr("")
    fallback_llm_base_url: str = ""
    fallback_llm_model: str = ""
    fallback_llm_input_cost_per_million: float | None = Field(default=None, ge=0)
    fallback_llm_output_cost_per_million: float | None = Field(default=None, ge=0)

    # Web research provider.
    tavily_api_key: SecretStr = SecretStr("")
    tavily_search_depth: str = "basic"
    tavily_max_results: int = Field(default=6, ge=1, le=20)
    tavily_timeout: float = Field(default=30.0, gt=0)
    tavily_max_retries: int = Field(default=2, ge=0, le=5)
    tavily_cache_ttl_seconds: int = Field(default=3600, ge=0)
    tavily_cache_max_entries: int = Field(default=256, ge=1)

    # Provider-independent research search configuration.
    research_search_provider: str = "tavily"
    research_max_concurrency: int = Field(default=3, ge=1, le=16)
    research_max_results_per_query: int = Field(default=6, ge=1, le=20)
    research_evidence_max_age_days: int = Field(default=30, ge=1, le=3650)

    # Provider registry & Wikivoyage settings.
    provider_default_timeout_seconds: float = Field(default=20.0, gt=0)
    provider_timeouts: dict[str, float] = Field(default_factory=dict)
    wikivoyage_enabled: bool = True
    wikivoyage_api_url: str = "https://en.wikivoyage.org/w/api.php"
    wikivoyage_user_agent: str = (
        "PlanMyTravel/0.1 (https://github.com/kapilsinghnegi/PlanMyTravel; travel-research)"
    )
    wikivoyage_timeout_seconds: float = Field(default=20.0, gt=0)
    wikivoyage_cache_ttl_seconds: int = Field(default=86_400, ge=0)
    wikivoyage_cache_max_entries: int = Field(default=256, ge=1)
    openstreetmap_enabled: bool = True
    openstreetmap_overpass_url: str = "https://overpass-api.de/api/interpreter"
    openstreetmap_user_agent: str = (
        "PlanMyTravel/0.1 (https://github.com/kapilsinghnegi/PlanMyTravel; open-travel-research)"
    )
    openstreetmap_timeout_seconds: float = Field(default=20.0, gt=0)
    openstreetmap_cache_ttl_seconds: int = Field(default=86_400, ge=0)
    openstreetmap_cache_max_entries: int = Field(default=256, ge=1)
    openstreetmap_max_results: int = Field(default=40, ge=1, le=200)
    openstreetmap_search_radius_meters: int = Field(default=5000, ge=500, le=25_000)

    # OurAirports offline/refreshable airport reference dataset (CC0).
    ourairports_enabled: bool = True
    ourairports_csv_url: str = "https://ourairports.com/data/airports.csv"
    ourairports_snapshot_path: str = ""
    ourairports_auto_refresh: bool = True
    ourairports_refresh_interval_seconds: int = Field(default=7 * 86_400, ge=3600)
    ourairports_timeout_seconds: float = Field(default=20.0, gt=0)
    ourairports_max_retries: int = Field(default=2, ge=0, le=5)
    ourairports_user_agent: str = (
        "PlanMyTravel/0.1 (https://github.com/kapilsinghnegi/PlanMyTravel; airport-reference)"
    )

    # OpenRouteService optional road routing provider (free hosted HeiGIT Directions v2 API).
    openrouteservice_enabled: bool = True
    openrouteservice_api_key: SecretStr = SecretStr("")
    openrouteservice_base_url: str = "https://api.heigit.org/openrouteservice"
    openrouteservice_profile: str = "driving-car"
    openrouteservice_timeout_seconds: float = Field(default=15.0, gt=0)
    openrouteservice_daily_limit: int = Field(default=2000, ge=1)
    openrouteservice_per_minute_limit: int = Field(default=40, ge=1)
    openrouteservice_cache_ttl_seconds: int = Field(default=7 * 86_400, ge=0)
    openrouteservice_cache_max_entries: int = Field(default=256, ge=1)
    openrouteservice_max_concurrency: int = Field(default=2, ge=1, le=8)

    # Destination research.
    research_reasoning_effort: str = "low"
    research_synthesis_max_completion_tokens: int = Field(default=3400, ge=256, le=4096)
    research_max_sources: int = Field(default=40, ge=1, le=100)
    research_evidence_max_chars: int = Field(default=3500, ge=500, le=20_000)
    research_max_concurrent_jobs: int = Field(default=1, ge=1, le=16)

    # Research worker.
    research_poll_interval: float = Field(
        default=2.0,
        gt=0,
        validation_alias=AliasChoices("RESEARCH_POLL_INTERVAL", "RESEARCH_WORKER_POLL_INTERVAL"),
    )
    research_lease_seconds: int = Field(default=180, ge=10)
    research_max_attempts: int = Field(default=3, ge=1, le=10)
    research_backoff_base_seconds: float = Field(default=5.0, ge=0)
    research_backoff_max_seconds: float = Field(default=300.0, ge=0)
    research_backoff_jitter_seconds: float = Field(default=2.0, ge=0)
    research_rate_limit_max_wait_seconds: float = Field(default=900.0, ge=0)
    research_daily_quota_max_wait_seconds: float = Field(default=86_400.0, ge=0)
    research_provider_cooldown_seconds: float = Field(default=900.0, ge=0)
    research_job_timeout_seconds: float = Field(default=300.0, gt=0)
    research_worker_id: str = ""

    frontend_url: str = "http://localhost:3000"
    cors_origins: str = "http://localhost:3000"

    secret_key: SecretStr = SecretStr("")
    provider_encryption_key: SecretStr = SecretStr("")
    provider_encryption_key_version: int = Field(default=1, ge=1)
    provider_encryption_fallback_keys: SecretStr = SecretStr("")
    guest_session_expire_days: int = Field(default=30, ge=1, le=365)
    guest_cookie_name: str = "pmt_guest"
    guest_csrf_cookie_name: str = "pmt_csrf"
    guest_cookie_domain: str = ""
    guest_cookie_samesite: str = "lax"
    guest_cookie_secure: bool | None = None
    legacy_guest_migration_enabled: bool = False
    legacy_guest_migration_until: str = ""

    # Rate limiting (shared across API workers via PostgreSQL or Redis)
    rate_limit_enabled: bool = True
    rate_limit_backend: str = "postgres"
    redis_url: str = ""
    trusted_proxy_headers: bool = False
    rate_limit_chat_limit: int = Field(default=30, ge=1)
    rate_limit_chat_window_seconds: int = Field(default=60, ge=1)
    rate_limit_research_limit: int = Field(default=6, ge=1)
    rate_limit_research_window_seconds: int = Field(default=60, ge=1)
    rate_limit_itinerary_limit: int = Field(default=10, ge=1)
    rate_limit_itinerary_window_seconds: int = Field(default=60, ge=1)
    rate_limit_auth_limit: int = Field(default=20, ge=1)
    rate_limit_auth_window_seconds: int = Field(default=60, ge=1)
    rate_limit_export_limit: int = Field(default=20, ge=1)
    rate_limit_export_window_seconds: int = Field(default=60, ge=1)
    rate_limit_shared_trip_limit: int = Field(default=30, ge=1)
    rate_limit_shared_trip_window_seconds: int = Field(default=60, ge=1)
    rate_limit_provider_settings_limit: int = Field(default=15, ge=1)
    rate_limit_provider_settings_window_seconds: int = Field(default=60, ge=1)
    rate_limit_booking_sync_limit: int = Field(default=20, ge=1)
    rate_limit_booking_sync_window_seconds: int = Field(default=60, ge=1)
    booking_verified_price_max_age_days: int = Field(default=7, ge=1, le=90)
    fx_provider_base_url: str = "https://api.frankfurter.dev"
    fx_timeout_seconds: float = Field(default=6.0, gt=0)
    fx_stale_max_age_days: int = Field(default=5, ge=1, le=30)
    fx_cache_refresh_hours: int = Field(default=12, ge=1, le=168)
    share_links_max_per_trip: int = Field(default=25, ge=1, le=200)

    # LangGraph checkpoint retention
    checkpoint_retention_keep_latest: int = Field(default=10, ge=1)
    checkpoint_retention_max_age_days: int = Field(default=30, ge=1)
    checkpoint_active_grace_seconds: int = Field(default=300, ge=0)
    checkpoint_prune_interval_seconds: float = Field(default=3600.0, ge=0)

    # Neon Managed Better Auth JWT / JWKS verification
    jwks_url: str = ""
    jwt_issuer: str = ""
    jwt_audience: str = ""
    jwks_cache_ttl_seconds: int = Field(default=3600, ge=30)

    log_level: str = "INFO"

    @field_validator(
        "groq_model",
        "llm_provider",
        "app_env",
        "fallback_llm_provider",
        "fallback_llm_model",
        "fallback_llm_base_url",
        "tavily_search_depth",
        "research_search_provider",
        "rate_limit_backend",
        "guest_cookie_samesite",
    )
    @classmethod
    def _strip(cls, value: str) -> str:
        return value.strip()

    @property
    def cors_origin_list(self) -> list[str]:
        origins = [origin.strip() for origin in self.cors_origins.split(",")]
        return [origin for origin in origins if origin]

    @property
    def resolved_jwt_issuers(self) -> list[str]:
        explicit = [item.strip().rstrip("/") for item in self.jwt_issuer.split(",") if item.strip()]
        if explicit:
            return explicit
        candidates: list[str] = []
        audience = self.resolved_jwt_audience.rstrip("/")
        if audience:
            candidates.append(audience)
        jwks = self.jwks_url.strip()
        if jwks.endswith("/.well-known/jwks.json"):
            base_path = jwks.removesuffix("/.well-known/jwks.json").rstrip("/")
            if base_path and base_path not in candidates:
                candidates.append(base_path)
        return candidates

    @property
    def resolved_jwt_issuer(self) -> str:
        issuers = self.resolved_jwt_issuers
        return issuers[0] if issuers else ""

    @property
    def resolved_jwt_audience(self) -> str:
        explicit = self.jwt_audience.strip()
        if explicit:
            return explicit
        jwks = self.jwks_url.strip()
        if not jwks:
            return ""
        parsed = urlparse(jwks)
        if parsed.scheme and parsed.netloc:
            return f"{parsed.scheme}://{parsed.netloc}"
        return ""

    @property
    def is_production(self) -> bool:
        return self.app_env.lower() == "production"

    @property
    def resolved_guest_cookie_secure(self) -> bool:
        if self.guest_cookie_secure is not None:
            return self.guest_cookie_secure
        return self.is_production

    @property
    def fallback_llm_configured(self) -> bool:
        return bool(
            self.fallback_llm_provider
            or self.fallback_llm_model
            or self.fallback_llm_base_url
            or self.fallback_llm_api_key.get_secret_value()
        )

    @property
    def research_provider_supported(self) -> bool:
        return self.research_search_provider.lower() in {"tavily"}

    def fallback_llm_is_complete(self) -> bool:
        if not self.fallback_llm_configured:
            return True
        return bool(
            self.fallback_llm_provider
            and self.fallback_llm_model
            and self.fallback_llm_api_key.get_secret_value()
            and (self.fallback_llm_base_url or self.fallback_llm_provider.lower() == "openai")
        )

    def validate_runtime(self, *, require_ai: bool = False, require_research: bool = False) -> None:
        """Fail fast when required runtime configuration is absent.

        The web app can start without an AI key so users still get a structured
        "provider not configured" message. Workers that actually need AI calls
        pass ``require_ai=True``.
        """
        missing: list[str] = []
        if not self.database_url:
            missing.append("DATABASE_URL")
        if not self.direct_database_url:
            missing.append("DIRECT_DATABASE_URL")
        if self.is_production:
            if not self.jwks_url.strip():
                missing.append("JWKS_URL")
            if not self.jwt_issuer.strip():
                missing.append("JWT_ISSUER")
            if not self.jwt_audience.strip():
                missing.append("JWT_AUDIENCE")
            if len(self.secret_key.get_secret_value().strip()) < 16:
                missing.append("SECRET_KEY (min 16 chars in production)")
            if not self.provider_encryption_key.get_secret_value().strip():
                missing.append("PROVIDER_ENCRYPTION_KEY (32-byte key required in production)")
            origins = self.cors_origin_list
            if not origins or "*" in origins:
                missing.append(
                    "CORS_ORIGINS (explicit non-wildcard origins required in production)"
                )
            if self.rate_limit_enabled:
                backend = self.rate_limit_backend.lower()
                if backend not in {"postgres", "redis"}:
                    missing.append(
                        "RATE_LIMIT_BACKEND (must be 'postgres' or 'redis' in production)"
                    )
                elif backend == "redis" and not self.redis_url.strip():
                    missing.append("REDIS_URL")
        if require_ai or require_research:
            has_primary = bool(self.groq_api_key.get_secret_value())
            has_fallback = bool(
                self.fallback_llm_configured
                and self.fallback_llm_is_complete()
                and self.fallback_llm_api_key.get_secret_value()
            )
            if not has_primary and not has_fallback:
                missing.append("GROQ_API_KEY")
        if require_research:
            if not self.research_provider_supported:
                missing.append(
                    "RESEARCH_SEARCH_PROVIDER (supported: tavily; "
                    f"got {self.research_search_provider or 'empty'})"
                )
            elif (
                self.research_search_provider.lower() == "tavily"
                and not self.tavily_api_key.get_secret_value()
            ):
                missing.append("TAVILY_API_KEY")
            if not self.fallback_llm_is_complete():
                missing.append(
                    "FALLBACK_LLM_PROVIDER, FALLBACK_LLM_MODEL, FALLBACK_LLM_API_KEY"
                    " and FALLBACK_LLM_BASE_URL"
                )
        if (
            self.provider_encryption_key.get_secret_value().strip()
            or self.provider_encryption_fallback_keys.get_secret_value().strip()
        ):
            from planmytravel.core.encryption import load_encryption_keyring

            try:
                load_encryption_keyring(self)
            except Exception as exc:
                missing.append(f"PROVIDER_ENCRYPTION_KEY ({exc})")
        if missing:
            joined = ", ".join(missing)
            raise RuntimeError(f"Missing required environment variables: {joined}")


def prepare_async_database_url(raw_url: str) -> tuple[URL, dict[str, object]]:
    """Return an asyncpg-compatible URL and connect arguments.

    Neon connection strings commonly include ``sslmode=require``. asyncpg uses
    ``ssl`` rather than ``sslmode``, so the query parameter is translated here.
    """
    if not raw_url:
        raise ValueError("Database URL is not configured")

    url = raw_url.strip()
    if url.startswith("postgres://"):
        url = "postgresql://" + url.removeprefix("postgres://")
    if url.startswith("postgresql://"):
        url = "postgresql+asyncpg://" + url.removeprefix("postgresql://")

    parsed = make_url(url)
    query = dict(parsed.query)
    sslmode = str(query.pop("sslmode", "")).lower()
    query.pop("channel_binding", None)
    parsed = parsed.set(query=query)

    connect_args: dict[str, object] = {}
    requires_ssl = sslmode in {"require", "verify-ca", "verify-full"}
    is_neon = bool(parsed.host and parsed.host.endswith("neon.tech"))
    if requires_ssl or is_neon:
        connect_args["ssl"] = True

    return parsed, connect_args


@lru_cache
def get_settings() -> Settings:
    return Settings()
