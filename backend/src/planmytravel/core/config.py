from functools import lru_cache

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL, make_url


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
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
    llm_temperature: float = 0.2
    llm_max_retries: int = 1
    llm_timeout: float = 30.0
    llm_max_completion_tokens: int = 2048
    llm_reasoning_effort: str = "low"

    frontend_url: str = "http://localhost:3000"
    cors_origins: str = "http://localhost:3000"

    secret_key: SecretStr = SecretStr("")
    guest_session_expire_days: int = Field(default=30, ge=1, le=365)

    log_level: str = "INFO"

    @field_validator("groq_model", "llm_provider", "app_env")
    @classmethod
    def _strip_and_lower(cls, value: str) -> str:
        return value.strip()

    @property
    def cors_origin_list(self) -> list[str]:
        origins = [origin.strip() for origin in self.cors_origins.split(",")]
        return [origin for origin in origins if origin]

    @property
    def is_production(self) -> bool:
        return self.app_env.lower() == "production"

    def validate_runtime(self) -> None:
        """Fail fast when required runtime configuration is absent."""
        missing: list[str] = []
        if not self.database_url:
            missing.append("DATABASE_URL")
        if not self.direct_database_url:
            missing.append("DIRECT_DATABASE_URL")
        if not self.groq_api_key.get_secret_value():
            missing.append("GROQ_API_KEY")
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
