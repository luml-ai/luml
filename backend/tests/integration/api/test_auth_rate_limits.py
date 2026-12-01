from unittest.mock import AsyncMock, patch
from uuid import uuid7

import httpx2
import pytest
from fastapi import FastAPI, HTTPException
from luml.api.auth import auth_router
from luml.api.platform_admin import platform_admin_routers
from luml.handlers.auth import AuthHandler
from luml.schemas.user import AuthProvider, User
from luml.settings import config


@pytest.mark.parametrize(
    ("path", "body", "handler"),
    [
        (
            "/auth/signin",
            {"email": "user@example.com", "password": "wrong-password"},
            "luml.api.auth.auth_handler.handle_signin",
        ),
        (
            "/auth/signup",
            {"email": "user@example.com", "password": "password"},
            "luml.api.auth.auth_handler.handle_signup",
        ),
        (
            "/auth/forgot-password",
            {"email": "user@example.com"},
            "luml.api.auth.auth_handler.send_password_reset_email",
        ),
        (
            "/auth/reset-password",
            {"new_password": "password"},
            "luml.api.auth.auth_handler.handle_reset_password",
        ),
        (
            "/platform-admin/auth/token",
            {
                "grant_type": "password",
                "email": "user@example.com",
                "password": "wrong-password",
            },
            "luml.api.platform_admin.platform_admin_auth_handler.issue_token",
        ),
    ],
)
async def test_email_limit_survives_changing_ip(
    path: str, body: dict[str, str], handler: str
) -> None:
    app = FastAPI()
    app.include_router(auth_router, prefix="/v1")
    app.include_router(platform_admin_routers, prefix="/v1")
    body = body.copy()
    if path.endswith("reset-password") and "forgot" not in path:
        body["reset_token"] = AuthHandler(
            secret_key=config.AUTH_SECRET_KEY
        )._generate_password_reset_token(
            User(id=uuid7(), email="user@example.com", auth_method=AuthProvider.EMAIL)
        )

    with (
        patch(
            handler, new_callable=AsyncMock, side_effect=HTTPException(401)
        ) as handle,
    ):
        for index in range(6):
            transport = httpx2.ASGITransport(app=app, client=(f"192.0.2.{index}", 1234))
            async with httpx2.AsyncClient(
                transport=transport, base_url="http://test"
            ) as client:
                response = await client.post(f"/v1{path}", json=body)
            assert response.status_code == (401 if index < 5 else 429)
        assert handle.await_count == 5
        assert 0 < int(response.headers["Retry-After"]) <= 60


async def test_ip_limit_survives_changing_email_and_forwarded_headers() -> None:
    app = FastAPI()
    app.include_router(auth_router, prefix="/v1")
    with (
        patch(
            "luml.api.auth.auth_handler.send_password_reset_email",
            new_callable=AsyncMock,
        ) as handle,
    ):
        transport = httpx2.ASGITransport(app=app, client=("192.0.2.1", 1234))
        async with httpx2.AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            for index in range(21):
                response = await client.post(
                    "/v1/auth/forgot-password",
                    json={"email": f"user{index}@example.com"},
                    headers={"X-Forwarded-For": f"192.0.2.{index}"},
                )
                assert response.status_code == (200 if index < 20 else 429)
        assert handle.await_count == 20


@pytest.mark.parametrize("rotate_host", [False, True])
@pytest.mark.parametrize(("rotate_email", "limit"), [(False, 5), (True, 20)])
async def test_signin_limits_survive_rotating_malformed_host(
    rotate_host: bool, rotate_email: bool, limit: int
) -> None:
    app = FastAPI()
    app.include_router(auth_router, prefix="/v1")
    with patch(
        "luml.api.auth.auth_handler.handle_signin",
        new_callable=AsyncMock,
        side_effect=HTTPException(401),
    ) as handle:
        transport = httpx2.ASGITransport(app=app, client=("192.0.2.1", 1234))
        async with httpx2.AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            for index in range(limit + 1):
                response = await client.post(
                    "/v1/auth/signin",
                    json={
                        "email": f"user{index if rotate_email else 0}@example.com",
                        "password": "wrong-password",
                    },
                    headers={"Host": f"x/{index}?"} if rotate_host else {},
                )
                assert response.status_code == (401 if index < limit else 429)

        assert handle.await_count == limit
        assert 0 < int(response.headers["Retry-After"]) <= 60


@pytest.mark.parametrize(("rotate_client", "limited"), [(False, True), (True, False)])
async def test_ip_limit_follows_client_ip_header_behind_rotating_proxies(
    monkeypatch: pytest.MonkeyPatch, rotate_client: bool, limited: bool
) -> None:
    monkeypatch.setattr(config, "CLIENT_IP_HEADER", "do-connecting-ip")
    app = FastAPI()
    app.include_router(auth_router, prefix="/v1")
    with patch(
        "luml.api.auth.auth_handler.handle_signin",
        new_callable=AsyncMock,
        side_effect=HTTPException(401),
    ):
        codes = []
        for index in range(21):
            transport = httpx2.ASGITransport(
                app=app, client=(f"10.0.0.{index % 3}", 1234)
            )
            async with httpx2.AsyncClient(
                transport=transport, base_url="http://test"
            ) as client:
                response = await client.post(
                    "/v1/auth/signin",
                    json={
                        "email": f"user{index}@example.com",
                        "password": "wrong-password",
                    },
                    headers={
                        "do-connecting-ip": f"203.0.113.{index if rotate_client else 7}"
                    },
                )
            codes.append(response.status_code)

    assert codes[:20] == [401] * 20
    assert codes[20] == (429 if limited else 401)
