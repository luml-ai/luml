import os
from functools import lru_cache
from typing import Annotated, Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    AUTH_SECRET_KEY: str
    BUCKET_SECRET_KEY: str
    AUTH_COOKIE_SAMESITE: Literal["lax", "strict", "none"] = "lax"

    POSTGRESQL_DSN: str
    REDIS_URL: str
    CLIENT_IP_HEADER: str | None = None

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

    SENDGRID_API_KEY: str
    SENDER_EMAIL: str

    TEMPLATE_ID_ACTIVATION_EMAIL: str = "d-6f44f2afe9c44bbfa523eba28092e078"
    TEMPLATE_ID_RESET_PASSWORD_EMAIL: str = "d-1a3be5478f454efeb7afc791e69ec613"
    TEMPLATE_ID_ORGANIZATION_INVITE_EMAIL: str = "d-e2074177754d47288a25da15d1c95eb2"
    TEMPLATE_ID_ADDED_TO_ORBIT_EMAIL: str = "d-f9f0925c82784b2f91a20c679ac532b3"

    LIVE_SESSION_EXPOSE_TOKEN_LIFETIME_SECONDS: int = 600
    LIVE_SESSION_VIEW_TOKEN_LIFETIME_SECONDS: int = 300
    LIVE_SESSION_RELAY_TOKEN_OVERLAP_SECONDS: int = 600
    # A session nobody has viewed for this long ends even while its agent
    # heartbeats, so a forgotten process cannot hold a limit slot forever.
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

    # quickfix, to be refactored later
    model_config = SettingsConfigDict(
        env_file=".env.test" if "PYTEST_VERSION" in os.environ else ".env",
        extra="ignore",
    )


@lru_cache
def get_config() -> Settings:
    return Settings()


config = get_config()
