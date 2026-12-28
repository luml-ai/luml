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

    @pytest.mark.parametrize(
        "token", [" pylf_v1_eu_privatetoken", "pylf_v1_eu_privatetoken\n"]
    )
    def test_logfire_token_drops_surrounding_whitespace(self, token: str) -> None:
        normalized = Settings(LOGFIRE_TOKEN=token).LOGFIRE_TOKEN

        assert normalized is not None
        assert normalized.get_secret_value() == "pylf_v1_eu_privatetoken"

    @pytest.mark.parametrize("token", ["", "  \n"])
    def test_blank_logfire_token_is_unset(self, token: str) -> None:
        assert Settings(LOGFIRE_TOKEN=token).LOGFIRE_TOKEN is None

    @pytest.mark.parametrize(
        "token",
        [
            "pylf_v1_eu_private\ntoken",
            "pylf_v1_eu_private token",
            "pylf_v1_eu_privat\u00e9",
        ],
    )
    def test_rejects_logfire_token_with_unusable_characters(self, token: str) -> None:
        with pytest.raises(ValidationError, match="LOGFIRE_TOKEN") as error:
            Settings(LOGFIRE_TOKEN=token)

        assert "privat" not in str(error.value)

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
