from collections.abc import AsyncIterator
from unittest.mock import AsyncMock, Mock, patch

import httpx2
import pytest
from asyncpg.exceptions import QueryCanceledError, SerializationError
from fastapi import Request
from fastapi.testclient import TestClient
from luml.infra.security import JWTAuthenticationBackend
from luml.service import AppService
from luml.settings import config
from sqlalchemy.exc import (
    DBAPIError,
    TimeoutError as PoolTimeoutError,
)


class TestService:
    too_large = {"detail": "The request body is too large"}
    database_timeouts = [
        pytest.param(
            PoolTimeoutError(
                "QueuePool limit of size 5 overflow 10 reached, "
                "connection timed out, timeout 5.00"
            ),
            503,
            "The server is busy",
            id="no free connection",
        ),
        pytest.param(
            DBAPIError(
                "SELECT pg_sleep(60)",
                None,
                QueryCanceledError("canceling statement due to statement timeout"),
            ),
            504,
            "The request took too long",
            id="statement timeout",
        ),
    ]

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

    async def test_an_11_mb_body_without_a_declared_length_gets_413(self) -> None:
        app = AppService()
        reached = Mock()

        @app.post("/body-check")
        def body_check(payload: dict[str, int]) -> dict[str, int]:
            reached()
            return payload

        async def eleven_megabytes() -> AsyncIterator[bytes]:
            for _ in range(11):
                yield b" " * 1_000_000

        async with httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.post("/body-check", content=eleven_megabytes())

        assert "content-length" not in response.request.headers
        assert response.status_code == 413
        assert response.json() == self.too_large
        reached.assert_not_called()

    def test_a_declared_body_over_the_limit_gets_413_before_the_route_runs(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(config, "MAX_REQUEST_BODY_BYTES", 1000)
        app = AppService()
        reached = Mock()

        @app.post("/action-check")
        def action_check() -> None:
            reached()

        response = TestClient(app).post("/action-check", content=b" " * 1001)

        assert response.request.headers["content-length"] == "1001"
        assert response.status_code == 413
        assert response.json() == self.too_large
        reached.assert_not_called()

    @pytest.mark.parametrize("declared", [True, False], ids=["declared", "chunked"])
    def test_a_body_at_the_limit_is_read_and_one_byte_more_gets_413(
        self, monkeypatch: pytest.MonkeyPatch, declared: bool
    ) -> None:
        monkeypatch.setattr(config, "MAX_REQUEST_BODY_BYTES", 1000)
        app = AppService()

        @app.post("/body-check")
        async def body_check(request: Request) -> dict[str, int]:
            return {"size": len(await request.body())}

        client = TestClient(app)
        responses = [
            client.post(
                "/body-check",
                content=b"x" * size if declared else iter([b"x" * size]),
            )
            for size in (1000, 1001)
        ]

        assert [response.json() for response in responses] == [
            {"size": 1000},
            self.too_large,
        ]
        assert responses[1].status_code == 413

    @pytest.mark.parametrize(("error", "status", "detail"), database_timeouts)
    def test_a_route_answers_a_database_timeout_readable_by_the_web_app(
        self, error: Exception, status: int, detail: str
    ) -> None:
        app = AppService()

        @app.get("/database-check")
        def database_check() -> None:
            raise error

        origin = config.CORS_ORIGINS.split(",")[0].strip()
        response = TestClient(app).get("/database-check", headers={"Origin": origin})

        assert response.status_code == status
        assert response.json() == {"detail": detail}
        assert response.headers["access-control-allow-origin"] == origin

    @pytest.mark.parametrize(("error", "status", "detail"), database_timeouts)
    def test_authentication_answers_a_database_timeout_the_same_way(
        self, error: Exception, status: int, detail: str
    ) -> None:
        app = AppService()

        with patch.object(
            JWTAuthenticationBackend, "authenticate", new=AsyncMock(side_effect=error)
        ):
            response = TestClient(app).get(
                "/v1/auth/api-keys/validate",
                headers={"Authorization": "Bearer dfs_key"},
            )

        assert response.status_code == status
        assert response.json() == {"detail": detail}

    def test_other_database_errors_stay_server_errors(self) -> None:
        app = AppService()

        @app.get("/database-check")
        def database_check() -> None:
            raise DBAPIError(
                "UPDATE users SET full_name = $1",
                None,
                SerializationError("could not serialize access"),
            )

        response = TestClient(app, raise_server_exceptions=False).get("/database-check")

        assert response.status_code == 500
