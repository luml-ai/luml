from fastapi.testclient import TestClient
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

    def test_retry_after_and_rate_limit_headers_are_exposed_to_the_web_app(
        self,
    ) -> None:
        app = AppService()

        @app.get("/cors-check")
        def cors_check() -> dict[str, bool]:
            return {"ok": True}

        origin = config.CORS_ORIGINS.split(",")[0].strip()
        response = TestClient(app).get("/cors-check", headers={"Origin": origin})

        assert response.status_code == 200
        assert response.headers["access-control-allow-origin"] == origin
        exposed = response.headers["access-control-expose-headers"].lower().split(",")
        assert {name.strip() for name in exposed} >= {
            "retry-after",
            "x-ratelimit-limit",
            "x-ratelimit-remaining",
            "x-ratelimit-reset",
        }
