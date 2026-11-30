from luml.settings import Settings


class TestSettings:
    def test_public_urls_drop_trailing_slash(self) -> None:
        settings = Settings(
            APP_URL="https://app.example.com/", API_URL="https://api.example.com/"
        )

        assert settings.APP_URL == "https://app.example.com"
        assert settings.API_URL == "https://api.example.com"
