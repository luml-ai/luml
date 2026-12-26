import os
from functools import lru_cache
from typing import Annotated, Literal, Self

import httpx2
from packaging.version import Version
from pydantic import (
    BaseModel,
    Field,
    NonNegativeInt,
    PositiveInt,
    SecretStr,
    field_validator,
    model_validator,
)
from pydantic_settings import BaseSettings, SettingsConfigDict


class RateLimit(BaseModel):
    value: PositiveInt
    window_seconds: PositiveInt
    mode: Literal["enforced", "log-only"]


class RateLimits(BaseModel):
    signup_per_ip: RateLimit = RateLimit(value=20, window_seconds=3600, mode="enforced")
    signup_per_email: RateLimit = RateLimit(
        value=5, window_seconds=3600, mode="enforced"
    )
    signin_failures_per_ip: RateLimit = RateLimit(
        value=60, window_seconds=60, mode="enforced"
    )
    signin_per_email: RateLimit = RateLimit(value=5, window_seconds=60, mode="enforced")
    password_failures_per_email: RateLimit = RateLimit(
        value=20, window_seconds=3600, mode="enforced"
    )
    google_signin_failures_per_ip: RateLimit = RateLimit(
        value=60, window_seconds=60, mode="enforced"
    )
    microsoft_signin_failures_per_ip: RateLimit = RateLimit(
        value=60, window_seconds=60, mode="enforced"
    )
    password_reset_request_per_ip: RateLimit = RateLimit(
        value=20, window_seconds=3600, mode="enforced"
    )
    password_reset_request_per_email: RateLimit = RateLimit(
        value=5, window_seconds=3600, mode="enforced"
    )
    password_reset_per_ip: RateLimit = RateLimit(
        value=60, window_seconds=60, mode="enforced"
    )
    password_reset_per_email: RateLimit = RateLimit(
        value=5, window_seconds=60, mode="enforced"
    )
    email_change_request_per_user: RateLimit = RateLimit(
        value=5, window_seconds=3600, mode="enforced"
    )
    email_change_confirmation_per_ip: RateLimit = RateLimit(
        value=60, window_seconds=60, mode="enforced"
    )
    platform_admin_token_per_ip: RateLimit = RateLimit(
        value=60, window_seconds=60, mode="enforced"
    )
    platform_admin_token_per_email: RateLimit = RateLimit(
        value=5, window_seconds=60, mode="enforced"
    )
    platform_admin_google_signin_failures_per_ip: RateLimit = RateLimit(
        value=60, window_seconds=60, mode="enforced"
    )
    password_change_per_user: RateLimit = RateLimit(
        value=5, window_seconds=60, mode="enforced"
    )
    invitation_per_organization: RateLimit = RateLimit(
        value=20, window_seconds=3600, mode="enforced"
    )
    invitation_per_invitee: RateLimit = RateLimit(
        value=3, window_seconds=3600, mode="enforced"
    )
    ownership_transfer_request_per_organization: RateLimit = RateLimit(
        value=20, window_seconds=3600, mode="enforced"
    )
    ownership_transfer_request_per_recipient: RateLimit = RateLimit(
        value=3, window_seconds=3600, mode="enforced"
    )
    browser_session_requests_per_user: RateLimit = RateLimit(
        value=600, window_seconds=60, mode="log-only"
    )
    api_key_requests_per_user: RateLimit = RateLimit(
        value=600, window_seconds=60, mode="log-only"
    )
    agent_requests_per_agent: RateLimit = RateLimit(
        value=600, window_seconds=60, mode="log-only"
    )
    satellite_access_checks_per_satellite: RateLimit = RateLimit(
        value=600, window_seconds=60, mode="log-only"
    )
    satellite_requests_per_satellite: RateLimit = RateLimit(
        value=120, window_seconds=60, mode="log-only"
    )
    relay_requests_per_relay: RateLimit = RateLimit(
        value=300, window_seconds=60, mode="log-only"
    )


class Settings(BaseSettings):
    AUTH_SECRET_KEY: str
    BUCKET_SECRET_KEY: str
    AUTH_COOKIE_SAMESITE: Literal["lax", "strict", "none"] = "lax"

    POSTGRESQL_DSN: str
    POSTGRESQL_STATEMENT_TIMEOUT_SECONDS: Annotated[
        float, Field(gt=0.0, le=2_147_483.0)
    ] = 30.0
    POSTGRESQL_POOL_SIZE: PositiveInt = 5
    POSTGRESQL_MAX_OVERFLOW: NonNegativeInt = 10
    POSTGRESQL_POOL_TIMEOUT_SECONDS: Annotated[float, Field(gt=0.0, lt=10.0)] = 5.0
    MAX_REQUEST_BODY_BYTES: PositiveInt = 10 * 1024 * 1024
    REDIS_URL: str
    CLIENT_IP_HEADER: str | None = None
    RATE_LIMITS: RateLimits = RateLimits()
    RATE_LIMIT_REDIS_TIMEOUT_SECONDS: Annotated[float, Field(gt=0.0)] = 0.2

    GOOGLE_CLIENT_ID: str
    GOOGLE_CLIENT_SECRET: str
    GOOGLE_REDIRECT_URI: str
    GOOGLE_AUTH_URL: str = "https://accounts.google.com/o/oauth2/v2/auth"
    GOOGLE_TOKEN_URL: str = "https://oauth2.googleapis.com/token"
    GOOGLE_USERINFO_URL: str = "https://www.googleapis.com/oauth2/v2/userinfo"

    MICROSOFT_CLIENT_ID: str
    MICROSOFT_CLIENT_SECRET: str
    MICROSOFT_TENANT: str
    MICROSOFT_REDIRECT_URI: str
    MICROSOFT_AUTH_URL: str = "https://login.microsoftonline.com"
    MICROSOFT_GRAPH_URL: str = "https://graph.microsoft.com/v1.0/me"

    APP_URL: str
    API_URL: str

    AGENT_GATEWAY_URL: str | None = None
    AGENT_GATEWAY_SECRET: SecretStr | None = None
    PRISMA_CLIENT_VERSION: str = "0.2.0"

    SENDGRID_API_KEY: str
    SENDER_EMAIL: str

    LIVE_SESSION_EXPOSE_TOKEN_LIFETIME_SECONDS: int = 600
    LIVE_SESSION_VIEW_TOKEN_LIFETIME_SECONDS: int = 300
    LIVE_SESSION_RELAY_TOKEN_OVERLAP_SECONDS: int = 600
    LIVE_SESSION_VIEWER_IDLE_SECONDS: int = 604800

    CORS_ORIGINS: str = "https://app.dataforce.studio,https://dev.dataforce.studio,https://app.luml.ai,https://dev.luml.ai"

    LOGFIRE_TOKEN: SecretStr | None = None
    LOGFIRE_ENVIRONMENT: Literal["dev", "staging", "prod"] = "dev"
    LOGFIRE_SERVICE_VERSION: str = "0.1.0"
    LOGFIRE_BASE_URL: Literal[
        "https://logfire-us.pydantic.dev", "https://logfire-eu.pydantic.dev"
    ] = "https://logfire-us.pydantic.dev"
    LOGFIRE_SAMPLE_RATE: Annotated[float, Field(ge=0.0, le=1.0)] = 0.05
    LOGFIRE_SLOW_TRACE_SECONDS: Annotated[float, Field(gt=0.0)] = 1.0
    LOGFIRE_MAX_RECORDS_PER_MINUTE: Annotated[int, Field(gt=0)] = 1000

    PLATFORM_ADMIN_EMAIL: str | None = None
    PLATFORM_ADMIN_AUTH_METHODS: str = "GOOGLE"
    PLATFORM_ADMIN_GOOGLE_REDIRECT_URI: str | None = None
    PLATFORM_ADMIN_GOOGLE_HOSTED_DOMAIN: str | None = None
    PLATFORM_ADMIN_TOKEN_EXPIRE: int = 3600

    @field_validator("APP_URL", "API_URL")
    @classmethod
    def strip_trailing_slash(cls, url: str) -> str:
        return url.rstrip("/")

    @field_validator("PRISMA_CLIENT_VERSION")
    @classmethod
    def normalize_client_version(cls, version: str) -> str:
        normalized = str(Version(version))
        if len(normalized) > 64:
            raise ValueError("The Prisma client version must fit in 64 characters")
        return normalized

    @model_validator(mode="after")
    def validate_agent_gateway(self) -> Self:
        if self.AGENT_GATEWAY_URL is None and self.AGENT_GATEWAY_SECRET is None:
            return self
        secret = (
            self.AGENT_GATEWAY_SECRET.get_secret_value()
            if self.AGENT_GATEWAY_SECRET
            else ""
        )
        if (
            not self.AGENT_GATEWAY_URL
            or len(secret) < 32
            or not secret.isascii()
            or not secret.isprintable()
            or " " in secret
        ):
            raise ValueError(
                "The agent gateway needs a URL and at least 32 visible ASCII "
                "characters in its bearer secret"
            )
        try:
            url = httpx2.URL(self.AGENT_GATEWAY_URL)
        except httpx2.InvalidURL:
            raise ValueError("Invalid agent gateway URL") from None
        local = url.host in {"localhost", "127.0.0.1", "::1"}
        if (
            not url.host
            or url.userinfo
            or url.query
            or url.fragment
            or not (url.scheme == "https" or (local and url.scheme == "http"))
        ):
            raise ValueError("Use an HTTPS gateway URL or a local HTTP server")
        return self

    model_config = SettingsConfigDict(
        env_file=".env.test" if "PYTEST_VERSION" in os.environ else ".env",
        env_nested_delimiter="__",
        nested_model_default_partial_update=True,
        extra="ignore",
        hide_input_in_errors=True,
    )


@lru_cache
def get_config() -> Settings:
    return Settings()


config = get_config()
