from typing import Any

import pytest
from luml.settings import Settings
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

    def test_terms_are_off_by_default(self) -> None:
        settings = Settings(TERMS_VERSION=" ", TERMS_URL="", PRIVACY_POLICY_URL=None)

        assert (
            settings.TERMS_VERSION,
            settings.TERMS_URL,
            settings.PRIVACY_POLICY_URL,
        ) == (None, None, None)

    def test_terms_settings_are_kept_when_all_are_given(self) -> None:
        settings = Settings(
            TERMS_VERSION="2026-12-06",
            TERMS_URL="https://example.com/terms",
            PRIVACY_POLICY_URL="https://example.com/privacy",
        )

        assert (
            settings.TERMS_VERSION,
            settings.TERMS_URL,
            settings.PRIVACY_POLICY_URL,
        ) == (
            "2026-12-06",
            "https://example.com/terms",
            "https://example.com/privacy",
        )

    @pytest.mark.parametrize(
        "given",
        [
            {"TERMS_VERSION": "2026-12-06"},
            {"TERMS_URL": "https://example.com/terms"},
            {
                "TERMS_VERSION": "2026-12-06",
                "TERMS_URL": "https://example.com/terms",
                "PRIVACY_POLICY_URL": " ",
            },
        ],
    )
    def test_terms_settings_must_come_together(self, given: dict[str, Any]) -> None:
        with pytest.raises(ValidationError, match="must be set together"):
            Settings(**given)

    def test_terms_version_longer_than_a_request_accepts_is_rejected(self) -> None:
        with pytest.raises(ValidationError, match="64 characters"):
            Settings(
                TERMS_VERSION="v" * 65,
                TERMS_URL="https://example.com/terms",
                PRIVACY_POLICY_URL="https://example.com/privacy",
            )

    def test_terms_version_is_measured_without_surrounding_whitespace(self) -> None:
        settings = Settings(
            TERMS_VERSION=f" {'v' * 64} ",
            TERMS_URL="https://example.com/terms",
            PRIVACY_POLICY_URL="https://example.com/privacy",
        )

        assert settings.TERMS_VERSION == "v" * 64
