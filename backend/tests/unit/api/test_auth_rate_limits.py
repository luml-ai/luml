import contextlib
from collections.abc import Iterator
from unittest.mock import AsyncMock, Mock, PropertyMock, patch
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from luml.api.auth import auth_router
from luml.api.platform_admin import platform_admin_routers
from luml.handlers.auth import AuthHandler
from luml.infra.rate_limits import Count, RateLimiter
from luml.infra.security import JWTAuthenticationBackend
from luml.schemas.auth import OAuthLogin, Token
from luml.schemas.platform_admin import PlatformAdminToken
from luml.schemas.user import AuthProvider, SignInResponse, User
from luml.settings import config
from starlette.middleware.authentication import AuthenticationMiddleware

from tests.support.auth import SIGNED_IN_USER
from tests.support.ids import USER_ID

ACCOUNT = User(id=uuid4(), email="user@example.com", auth_method=AuthProvider.EMAIL)


@pytest.fixture
def client() -> Iterator[TestClient]:
    app = FastAPI()
    app.include_router(auth_router, prefix="/v1")
    app.include_router(platform_admin_routers, prefix="/v1")
    app.add_middleware(AuthenticationMiddleware, backend=JWTAuthenticationBackend())
    with (
        patch.object(
            JWTAuthenticationBackend,
            "authenticate",
            new=AsyncMock(return_value=SIGNED_IN_USER),
        ),
        TestClient(app) as client,
    ):
        yield client


@pytest.fixture
def counted(monkeypatch: pytest.MonkeyPatch) -> list[tuple[Count, ...]]:
    calls: list[tuple[Count, ...]] = []

    def record(*counts: Count) -> contextlib.nullcontext[None]:
        calls.append(counts)
        return contextlib.nullcontext()

    for module in ("luml.api.auth", "luml.api.platform_admin"):
        monkeypatch.setattr(f"{module}.limit_auth_attempts", record)
        monkeypatch.setattr(f"{module}.limit_attempts", record)
    return calls


@pytest.fixture
def oauth_state() -> Iterator[None]:
    with (
        patch("luml.api.auth.google_auth_handler.validate_oauth_state"),
        patch("luml.api.auth.microsoft_auth_handler.validate_oauth_state"),
    ):
        yield


def reset_token(secret_key: str = config.AUTH_SECRET_KEY) -> str:
    return AuthHandler(secret_key=secret_key)._generate_password_reset_token(ACCOUNT)


class TestAuthRateLimits:
    signed_in = SignInResponse(
        token=Token(access_token="access", token_type="bearer"), user_id=ACCOUNT.id
    )
    admin_token = PlatformAdminToken(access_token="token", expires_in=60)
    detail = {"detail": "Done"}
    routes = [
        pytest.param(
            "post",
            "/v1/auth/signin",
            {"email": "u@example.com", "password": "password"},
            ("luml.api.auth.auth_handler.handle_signin", signed_in),
            (
                Count("signin_failures_per_ip", "ip:testclient", failures_only=True),
                Count("signin_per_email", "email:u@example.com"),
                Count(
                    "password_failures_per_email",
                    "email:u@example.com",
                    failures_only=True,
                ),
            ),
            id="signin",
        ),
        pytest.param(
            "post",
            "/v1/auth/signup",
            {"email": "u@example.com", "password": "password"},
            ("luml.api.auth.auth_handler.handle_signup", detail),
            (
                Count("signup_per_ip", "ip:testclient"),
                Count("signup_per_email", "email:u@example.com"),
            ),
            id="signup",
        ),
        pytest.param(
            "post",
            "/v1/auth/forgot-password",
            {"email": "u@example.com"},
            ("luml.api.auth.auth_handler.send_password_reset_email", None),
            (
                Count("password_reset_request_per_ip", "ip:testclient"),
                Count("password_reset_request_per_email", "email:u@example.com"),
            ),
            id="forgot-password",
        ),
        pytest.param(
            "post",
            "/v1/auth/reset-password",
            {"reset_token": "invalid", "new_password": "password"},
            ("luml.api.auth.auth_handler.handle_reset_password", None),
            (Count("password_reset_per_ip", "ip:testclient"),),
            id="reset-password",
        ),
        pytest.param(
            "post",
            "/v1/auth/change-email",
            {"current_password": "password", "new_email": "new@example.com"},
            ("luml.api.auth.auth_handler.handle_change_email", detail),
            (
                Count(
                    "email_change_request_per_user",
                    f"user:{USER_ID}",
                    caller_id=str(USER_ID),
                ),
            ),
            id="change-email",
        ),
        pytest.param(
            "get",
            "/v1/auth/change-email/confirm?token=token",
            None,
            ("luml.api.auth.auth_handler.handle_confirm_email_change", None),
            (Count("email_change_confirmation_per_ip", "ip:testclient"),),
            id="change-email-confirm",
        ),
        pytest.param(
            "post",
            "/v1/platform-admin/auth/token",
            {"grant_type": "password", "email": "u@example.com", "password": "pw"},
            (
                "luml.api.platform_admin.platform_admin_auth_handler.issue_token",
                admin_token,
            ),
            (
                Count("platform_admin_token_per_ip", "ip:testclient"),
                Count("platform_admin_token_per_email", "email:u@example.com"),
                Count(
                    "password_failures_per_email",
                    "email:u@example.com",
                    failures_only=True,
                ),
            ),
            id="platform-admin-token",
        ),
    ]
    oauth_login = OAuthLogin(
        token=Token(access_token="access", token_type="bearer"), user_id=ACCOUNT.id
    )
    callbacks = [
        pytest.param(
            "/v1/auth/google/callback",
            "google_signin_failures_per_ip",
            ("luml.api.auth.google_auth_handler.handle_oauth", oauth_login),
            id="google",
        ),
        pytest.param(
            "/v1/auth/microsoft/callback",
            "microsoft_signin_failures_per_ip",
            ("luml.api.auth.microsoft_auth_handler.handle_oauth", oauth_login),
            id="microsoft",
        ),
        pytest.param(
            "/v1/platform-admin/auth/google/callback",
            "platform_admin_google_signin_failures_per_ip",
            (
                "luml.api.platform_admin.platform_admin_auth_handler"
                ".google_callback_redirect",
                "http://127.0.0.1:53682/callback?code=login-code",
            ),
            id="platform-admin-google",
        ),
    ]

    @pytest.mark.parametrize(("method", "path", "body", "handler", "counts"), routes)
    def test_limited_requests_do_not_reach_handlers(
        self,
        client: TestClient,
        monkeypatch: pytest.MonkeyPatch,
        method: str,
        path: str,
        body: dict[str, str] | None,
        handler: tuple[str, object],
        counts: tuple[Count, ...],
    ) -> None:
        script = AsyncMock(side_effect=lambda keys, args: [1_000, 41_500] * len(keys))
        monkeypatch.setattr(
            "luml.infra.rate_limits.rate_limiter",
            RateLimiter(Mock(register_script=Mock(return_value=script))),
        )

        with patch(handler[0], new_callable=AsyncMock) as handle:
            response = client.request(method, path, json=body)

        assert response.status_code == 429
        assert response.headers["Retry-After"] == "42"
        assert response.json() == {"detail": "Too many authentication attempts"}
        handle.assert_not_awaited()
        script.assert_awaited_once()

    @pytest.mark.parametrize(("method", "path", "body", "handler", "counts"), routes)
    def test_each_route_counts_its_own_limits(
        self,
        client: TestClient,
        counted: list[tuple[Count, ...]],
        method: str,
        path: str,
        body: dict[str, str] | None,
        handler: tuple[str, object],
        counts: tuple[Count, ...],
    ) -> None:
        with patch(handler[0], new_callable=AsyncMock, return_value=handler[1]):
            response = client.request(method, path, json=body, follow_redirects=False)

        assert response.status_code < 400
        assert counted == [counts]

    def test_email_counts_ignore_case_and_forwarded_headers(
        self, client: TestClient, counted: list[tuple[Count, ...]]
    ) -> None:
        with patch(
            "luml.api.auth.auth_handler.send_password_reset_email",
            new_callable=AsyncMock,
        ):
            for email, forwarded in [
                ("User@example.com", "1.2.3.4"),
                ("user@example.com", "5.6.7.8"),
            ]:
                response = client.post(
                    "/v1/auth/forgot-password",
                    json={"email": email},
                    headers={"X-Forwarded-For": forwarded},
                )
                assert response.status_code == 200

        assert counted[0] == counted[1]

    @pytest.mark.parametrize("host", ["testserver", "x/1?", "x/2?", "x#fragment"])
    def test_counts_ignore_the_host_header_and_the_url(
        self, client: TestClient, counted: list[tuple[Count, ...]], host: str
    ) -> None:
        with (
            patch(
                "starlette.requests.Request.url",
                new_callable=PropertyMock,
                side_effect=AssertionError("rate limits must use the ASGI scope"),
            ),
            patch(
                "luml.api.auth.auth_handler.handle_signin",
                new_callable=AsyncMock,
                return_value=self.signed_in,
            ),
        ):
            for headers in [{}, {"Host": host}]:
                response = client.post(
                    "/v1/auth/signin",
                    json={"email": "u@example.com", "password": "password"},
                    headers=headers,
                )
                assert response.status_code == 200

        assert counted[0] == counted[1]

    def test_reset_counts_use_only_a_verified_password_reset_identity(
        self, client: TestClient, counted: list[tuple[Count, ...]]
    ) -> None:
        tokens = [
            reset_token(),
            AuthHandler(secret_key=config.AUTH_SECRET_KEY)
            ._create_tokens(ACCOUNT)
            .access_token,
            reset_token(secret_key="wrong-key-" * 4),
            "invalid",
        ]
        with patch(
            "luml.api.auth.auth_handler.handle_reset_password", new_callable=AsyncMock
        ):
            for token in tokens:
                response = client.post(
                    "/v1/auth/reset-password",
                    json={"reset_token": token, "new_password": "password"},
                )
                assert response.status_code == 200

        ip = Count("password_reset_per_ip", "ip:testclient")
        assert counted == [
            (ip, Count("password_reset_per_email", f"email:{ACCOUNT.id}")),
            (ip,),
            (ip,),
            (ip,),
        ]

    def test_google_code_grant_is_not_counted(
        self, client: TestClient, counted: list[tuple[Count, ...]]
    ) -> None:
        with patch(
            "luml.api.platform_admin.platform_admin_auth_handler.issue_token",
            new_callable=AsyncMock,
            return_value=self.admin_token,
        ):
            response = client.post(
                "/v1/platform-admin/auth/token",
                json={
                    "grant_type": "google_code",
                    "code": "code",
                    "code_verifier": "v" * 43,
                },
            )

        assert response.status_code == 200
        assert counted == []

    @pytest.mark.parametrize(("path", "limit", "handler"), callbacks)
    def test_refused_callbacks_never_reach_the_provider(
        self,
        client: TestClient,
        rate_limit_script: AsyncMock,
        path: str,
        limit: str,
        handler: tuple[str, object],
    ) -> None:
        rate_limit_script.side_effect = lambda keys, args: [61, 41_500] * len(keys)

        with patch(handler[0], new_callable=AsyncMock) as handle:
            response = client.get(
                path, params={"state": "state", "code": "code"}, follow_redirects=False
            )

        assert response.status_code == 429
        assert response.headers["Retry-After"] == "42"
        assert response.json() == {"detail": "Too many requests"}
        handle.assert_not_awaited()
        rate_limit_script.assert_awaited_once()

    @pytest.mark.parametrize(("path", "limit", "handler"), callbacks)
    def test_callbacks_count_their_failures_per_ip(
        self,
        client: TestClient,
        counted: list[tuple[Count, ...]],
        oauth_state: None,
        path: str,
        limit: str,
        handler: tuple[str, object],
    ) -> None:
        with patch(handler[0], new_callable=AsyncMock, return_value=handler[1]):
            response = client.get(
                path, params={"state": "state", "code": "code"}, follow_redirects=False
            )

        assert response.status_code < 400
        assert counted == [(Count(limit, "ip:testclient", failures_only=True),)]
