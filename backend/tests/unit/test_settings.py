import pytest
from luml.settings import RateLimit, RateLimits, Settings
from pydantic import SecretStr, ValidationError


class TestSettings:
    def test_normalizes_prisma_release_for_the_client(self) -> None:
        assert (
            Settings(PRISMA_CLIENT_VERSION="v1.2RC01").PRISMA_CLIENT_VERSION == "1.2rc1"
        )

    @pytest.mark.parametrize("version", ["not a release", "1+" + "a" * 63])
    def test_rejects_unusable_prisma_releases(self, version: str) -> None:
        with pytest.raises(ValidationError, match="PRISMA_CLIENT_VERSION"):
            Settings(PRISMA_CLIENT_VERSION=version)

    def test_public_urls_drop_trailing_slash(self) -> None:
        settings = Settings(
            APP_URL="https://app.example.com/", API_URL="https://api.example.com/"
        )

        assert settings.APP_URL == "https://app.example.com"
        assert settings.API_URL == "https://api.example.com"

    @pytest.mark.parametrize(
        ("url", "secret"),
        [
            ("https://gateway.example", None),
            (None, "s" * 32),
            ("https://gateway.example", "short"),
            ("https://gateway.example", " " * 32),
            ("http://gateway.example", "s" * 32),
            ("https://user:password@gateway.example", "s" * 32),
            ("https://gateway.example:bad", "s" * 32),
        ],
    )
    def test_gateway_requires_a_secure_endpoint_and_bearer_secret(
        self, url: str | None, secret: str | None
    ) -> None:
        with pytest.raises(ValidationError, match="gateway"):
            Settings(
                AGENT_GATEWAY_URL=url,
                AGENT_GATEWAY_SECRET=SecretStr(secret) if secret else None,
            )

    def test_rate_limits_default_to_the_release_table(self) -> None:
        assert {
            name: (limit.value, limit.window_seconds, limit.mode)
            for name, limit in RateLimits()
        } == {
            "signup_per_ip": (20, 3600, "enforced"),
            "signup_per_email": (5, 3600, "enforced"),
            "signin_failures_per_ip": (60, 60, "enforced"),
            "signin_per_email": (5, 60, "enforced"),
            "password_failures_per_email": (20, 3600, "enforced"),
            "google_signin_failures_per_ip": (60, 60, "enforced"),
            "microsoft_signin_failures_per_ip": (60, 60, "enforced"),
            "password_reset_request_per_ip": (20, 3600, "enforced"),
            "password_reset_request_per_email": (5, 3600, "enforced"),
            "password_reset_per_ip": (60, 60, "enforced"),
            "password_reset_per_email": (5, 60, "enforced"),
            "email_change_request_per_user": (5, 3600, "enforced"),
            "email_change_confirmation_per_ip": (60, 60, "enforced"),
            "platform_admin_token_per_ip": (60, 60, "enforced"),
            "platform_admin_token_per_email": (5, 60, "enforced"),
            "platform_admin_google_signin_failures_per_ip": (60, 60, "enforced"),
            "password_change_per_user": (5, 60, "enforced"),
            "invitation_per_organization": (20, 3600, "enforced"),
            "invitation_per_invitee": (3, 3600, "enforced"),
            "ownership_transfer_request_per_organization": (20, 3600, "enforced"),
            "ownership_transfer_request_per_recipient": (3, 3600, "enforced"),
            "browser_session_requests_per_user": (600, 60, "log-only"),
            "api_key_requests_per_user": (600, 60, "log-only"),
            "agent_requests_per_agent": (600, 60, "log-only"),
            "satellite_access_checks_per_satellite": (600, 60, "log-only"),
            "satellite_requests_per_satellite": (120, 60, "log-only"),
            "relay_requests_per_relay": (300, 60, "log-only"),
        }
        assert Settings.model_fields["RATE_LIMIT_REDIS_TIMEOUT_SECONDS"].default == 0.2

    def test_each_rate_limit_field_is_set_on_its_own_from_the_environment(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("RATE_LIMITS__SIGNIN_FAILURES_PER_IP__MODE", "log-only")
        monkeypatch.setenv("RATE_LIMITS__SIGNIN_PER_EMAIL__VALUE", "10")
        monkeypatch.setenv("RATE_LIMIT_REDIS_TIMEOUT_SECONDS", "0.5")

        settings = Settings()
        limits, timeout = (
            settings.RATE_LIMITS,
            settings.RATE_LIMIT_REDIS_TIMEOUT_SECONDS,
        )

        assert limits == RateLimits(
            signin_failures_per_ip=RateLimit(
                value=60, window_seconds=60, mode="log-only"
            ),
            signin_per_email=RateLimit(value=10, window_seconds=60, mode="enforced"),
        )
        assert timeout == 0.5

    @pytest.mark.parametrize(
        ("name", "value"),
        [
            ("RATE_LIMITS__SIGNUP_PER_IP__MODE", "off"),
            ("RATE_LIMITS__SIGNUP_PER_IP__VALUE", "0"),
            ("RATE_LIMITS__SIGNUP_PER_IP__WINDOW_SECONDS", "-1"),
            ("RATE_LIMIT_REDIS_TIMEOUT_SECONDS", "0"),
        ],
    )
    def test_rejects_unusable_rate_limits(
        self, monkeypatch: pytest.MonkeyPatch, name: str, value: str
    ) -> None:
        monkeypatch.setenv(name, value)

        with pytest.raises(ValidationError, match="RATE_LIMIT"):
            Settings()

    def test_database_and_request_body_limits_default_to_the_release_values(
        self,
    ) -> None:
        assert {
            name: Settings.model_fields[name].default
            for name in (
                "POSTGRESQL_STATEMENT_TIMEOUT_SECONDS",
                "POSTGRESQL_POOL_SIZE",
                "POSTGRESQL_MAX_OVERFLOW",
                "POSTGRESQL_POOL_TIMEOUT_SECONDS",
                "MAX_REQUEST_BODY_BYTES",
            )
        } == {
            "POSTGRESQL_STATEMENT_TIMEOUT_SECONDS": 30.0,
            "POSTGRESQL_POOL_SIZE": 5,
            "POSTGRESQL_MAX_OVERFLOW": 10,
            "POSTGRESQL_POOL_TIMEOUT_SECONDS": 5.0,
            "MAX_REQUEST_BODY_BYTES": 10 * 1024 * 1024,
        }

    def test_accepts_the_longest_statement_timeout_postgres_takes(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("POSTGRESQL_STATEMENT_TIMEOUT_SECONDS", "2147483")

        assert Settings().POSTGRESQL_STATEMENT_TIMEOUT_SECONDS == 2147483.0

    @pytest.mark.parametrize(
        ("name", "value"),
        [
            ("POSTGRESQL_STATEMENT_TIMEOUT_SECONDS", "0"),
            ("POSTGRESQL_STATEMENT_TIMEOUT_SECONDS", "2147484"),
            ("POSTGRESQL_STATEMENT_TIMEOUT_SECONDS", "inf"),
            ("POSTGRESQL_POOL_SIZE", "0"),
            ("POSTGRESQL_MAX_OVERFLOW", "-1"),
            ("POSTGRESQL_POOL_TIMEOUT_SECONDS", "0"),
            ("POSTGRESQL_POOL_TIMEOUT_SECONDS", "10"),
            ("MAX_REQUEST_BODY_BYTES", "0"),
        ],
    )
    def test_rejects_unusable_database_and_request_body_limits(
        self, monkeypatch: pytest.MonkeyPatch, name: str, value: str
    ) -> None:
        monkeypatch.setenv(name, value)

        with pytest.raises(ValidationError, match=name):
            Settings()
