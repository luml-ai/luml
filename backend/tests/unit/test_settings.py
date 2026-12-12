import pytest
from luml.settings import Settings
from pydantic import ValidationError


class TestSettings:
    def test_public_urls_drop_trailing_slash(self) -> None:
        settings = Settings(
            APP_URL="https://app.example.com/", API_URL="https://api.example.com/"
        )

        assert settings.APP_URL == "https://app.example.com"
        assert settings.API_URL == "https://api.example.com"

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
    def test_terms_settings_must_come_together(self, given: dict[str, str]) -> None:
        with pytest.raises(ValidationError, match="must be set together"):
            Settings(**given)
