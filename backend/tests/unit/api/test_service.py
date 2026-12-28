import logging

import pytest
from fastapi.testclient import TestClient
from luml.handlers.platform_admin import PLATFORM_ADMIN_LOGGER
from luml.handlers.platform_admin_auth import PlatformAdminConfig
from luml.service import AppService
from luml.settings import config


class TestService:
    def test_openapi_keeps_metadata_and_authentication_after_routes_change(
        self,
    ) -> None:
        app = AppService()
        app.openapi()

        @app.get("/schema-check")
        def schema_check() -> dict[str, bool]:
            return {"ok": True}

        schema = TestClient(app).get("/openapi.json").json()

        assert "/schema-check" in schema["paths"]
        assert schema["info"] == {
            "title": "LUML AI API",
            "version": "1.0.0",
            "description": "API docs for LUML AI",
        }
        assert schema["components"]["securitySchemes"]["BearerAuth"] == {
            "type": "http",
            "scheme": "bearer",
            "bearerFormat": "JWT",
        }
        assert schema["security"] == [{"BearerAuth": []}]

    def test_json_body_without_content_type_is_parsed(self) -> None:
        app = AppService()

        @app.post("/body-check")
        def body_check(payload: dict[str, int]) -> dict[str, int]:
            return payload

        response = TestClient(app).post("/body-check", content=b'{"value": 1}')

        assert "content-type" not in response.request.headers
        assert response.status_code == 200
        assert response.json() == {"value": 1}

    def test_json_body_with_a_non_json_content_type_is_rejected(self) -> None:
        app = AppService()

        @app.post("/body-check")
        def body_check(payload: dict[str, int]) -> dict[str, int]:
            return payload

        response = TestClient(app).post(
            "/body-check",
            content=b'{"value": 1}',
            headers={"Content-Type": "text/plain"},
        )

        assert response.status_code == 422

    def test_platform_admin_start_is_logged_without_the_admin_email(
        self, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        enabled = PlatformAdminConfig.from_settings(
            config.model_copy(
                update={
                    "PLATFORM_ADMIN_EMAIL": "admin@luml.ai",
                    "PLATFORM_ADMIN_AUTH_METHODS": "GOOGLE,EMAIL",
                    "PLATFORM_ADMIN_GOOGLE_REDIRECT_URI": (
                        "https://api.example.com/v1/platform-admin/auth/google/callback"
                    ),
                }
            )
        )
        monkeypatch.setattr("luml.service.platform_admin_config", enabled)
        monkeypatch.setattr(
            "luml.service.configure_platform_admin_logging", lambda: None
        )
        monkeypatch.setattr(logging.getLogger(PLATFORM_ADMIN_LOGGER), "disabled", False)

        with caplog.at_level(logging.INFO, logger=PLATFORM_ADMIN_LOGGER):
            AppService()

        assert caplog.messages == ["Platform admin enabled via EMAIL, GOOGLE"]
