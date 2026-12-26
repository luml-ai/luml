import asyncio
import logging
import time
from collections.abc import Iterator
from unittest.mock import AsyncMock, Mock, patch
from urllib.parse import parse_qs, urlencode, urlparse
from uuid import uuid7

import httpx2
import pytest
from fastapi import FastAPI, HTTPException
from luml.api.auth import auth_router, google_auth_handler, microsoft_auth_handler
from luml.api.platform_admin import platform_admin_routers
from luml.clients.oauth_providers import (
    OAuthGoogleProvider,
    OAuthMicrosoftProvider,
    OAuthProvider,
)
from luml.handlers.auth import AuthHandler
from luml.handlers.emails import EmailHandler
from luml.handlers.platform_admin_auth import (
    PlatformAdminAuthHandler,
    PlatformAdminConfig,
    code_challenge_for,
)
from luml.infra.exceptions import AuthError
from luml.infra.rate_limits import RateLimitHeadersMiddleware
from luml.infra.security import JWTAuthenticationBackend
from luml.repositories.users import UserRepository
from luml.schemas.auth import OAuthLogin, Token, UserInfo
from luml.schemas.platform_admin import PlatformAdminToken
from luml.schemas.user import AuthProvider, CreateUser, SignInResponse, SignInUser, User
from luml.service import AppService
from luml.settings import RateLimit, config
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.support.auth import ANONYMOUS, CALLER_EMAIL, SIGNED_IN_USER, Principal
from tests.support.ids import USER_ID
from tests.support.rate_limits import UNLIMITED, set_limits

RIGHT_PASSWORD = "right-password"


@pytest.fixture
def app() -> FastAPI:
    app = FastAPI()
    app.include_router(auth_router, prefix="/v1")
    app.include_router(platform_admin_routers, prefix="/v1")
    app.add_middleware(RateLimitHeadersMiddleware)
    return app


@pytest.fixture
def password_check() -> Iterator[AsyncMock]:
    def check(user: SignInUser) -> SignInResponse:
        time.sleep(0.01)
        if user.password != RIGHT_PASSWORD:
            raise HTTPException(401, "Invalid email or password")
        return SignInResponse(
            token=Token(access_token="access", token_type="bearer"), user_id=uuid7()
        )

    with patch(
        "luml.api.auth.auth_handler.handle_signin",
        new_callable=AsyncMock,
        side_effect=check,
    ) as handler:
        yield handler


async def request(
    app: FastAPI,
    method: str,
    path: str,
    *,
    ip: str = "192.0.2.1",
    json: object = None,
    headers: dict[str, str] | None = None,
) -> httpx2.Response:
    transport = httpx2.ASGITransport(app=app, client=(ip, 1234))
    async with httpx2.AsyncClient(
        transport=transport, base_url="http://test"
    ) as client:
        return await client.request(method, f"/v1{path}", json=json, headers=headers)


async def sign_in(
    app: FastAPI, email: str, password: str, ip: str = "192.0.2.1"
) -> httpx2.Response:
    return await request(
        app,
        "POST",
        "/auth/signin",
        ip=ip,
        json={"email": email, "password": password},
    )


def reset_token(email: str = "user@example.com") -> str:
    return AuthHandler(
        secret_key=config.AUTH_SECRET_KEY
    )._generate_password_reset_token(
        User(id=uuid7(), email=email, auth_method=AuthProvider.EMAIL)
    )


async def oauth_callback(
    app: FastAPI, provider: str, code: str, ip: str = "192.0.2.1"
) -> httpx2.Response:
    handler = google_auth_handler if provider == "google" else microsoft_auth_handler
    state = handler.create_oauth_state()
    return await request(
        app,
        "GET",
        f"/auth/{provider}/callback?{urlencode({'state': state, 'code': code})}",
        ip=ip,
        headers={"Cookie": f"__Host-oauth_{provider}_state={state}"},
    )


class TestAuthRateLimits:
    rate_limit_headers = (
        "X-RateLimit-Limit",
        "X-RateLimit-Remaining",
        "X-RateLimit-Reset",
    )

    async def test_an_office_signs_in_from_one_ip(
        self, app: FastAPI, password_check: AsyncMock
    ) -> None:
        for index in range(100):
            response = await sign_in(app, f"user{index}@example.com", RIGHT_PASSWORD)
            assert response.status_code == 200
            assert not [
                name for name in self.rate_limit_headers if name in response.headers
            ]

    async def test_sixty_failed_sign_ins_lock_the_ip_also_for_the_right_password(
        self, app: FastAPI, password_check: AsyncMock
    ) -> None:
        for index in range(60):
            response = await sign_in(app, f"user{index}@example.com", "wrong")
            assert response.status_code == 401

        response = await sign_in(app, "user60@example.com", RIGHT_PASSWORD)

        assert response.status_code == 429
        assert response.json() == {"detail": "Too many authentication attempts"}
        assert 0 < int(response.headers["Retry-After"]) <= 60
        assert not [
            name for name in self.rate_limit_headers if name in response.headers
        ]
        assert password_check.await_count == 60

    async def test_a_successful_sign_in_neither_counts_nor_clears_failures(
        self, app: FastAPI, password_check: AsyncMock
    ) -> None:
        codes = []
        for index in range(61):
            password = RIGHT_PASSWORD if index == 30 else "wrong"
            response = await sign_in(app, f"user{index}@example.com", password)
            codes.append(response.status_code)

        assert codes == [401] * 30 + [200] + [401] * 30
        assert (await sign_in(app, "user61@example.com", "wrong")).status_code == 429

    async def test_parallel_failed_sign_ins_stay_within_the_ip_limit(
        self, app: FastAPI, password_check: AsyncMock
    ) -> None:
        responses = await asyncio.gather(
            *(sign_in(app, f"user{index}@example.com", "wrong") for index in range(200))
        )

        codes = [response.status_code for response in responses]
        assert codes.count(401) <= 60
        assert codes.count(401) + codes.count(429) == 200

    async def test_one_ipv6_network_shares_one_counter(
        self, app: FastAPI, password_check: AsyncMock
    ) -> None:
        for index in range(60):
            response = await sign_in(
                app, f"user{index}@example.com", "wrong", ip=f"2001:db8:1:2::{index:x}"
            )
            assert response.status_code == 401

        same_network = await sign_in(
            app, "user60@example.com", RIGHT_PASSWORD, ip="2001:db8:1:2:ffff::1"
        )
        other_network = await sign_in(
            app, "user61@example.com", RIGHT_PASSWORD, ip="2001:db8:1:3::1"
        )

        assert same_network.status_code == 429
        assert other_network.status_code == 200

    async def test_log_only_failed_sign_ins_pass_and_are_logged_without_an_id(
        self,
        app: FastAPI,
        password_check: AsyncMock,
        monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        monkeypatch.setattr(
            config,
            "RATE_LIMITS",
            config.RATE_LIMITS.model_copy(
                update={
                    "signin_failures_per_ip": RateLimit(
                        value=60, window_seconds=60, mode="log-only"
                    )
                }
            ),
        )

        with caplog.at_level(logging.WARNING, logger="luml.infra.rate_limits"):
            for index in range(130):
                response = await sign_in(app, f"user{index}@example.com", "wrong")
                assert response.status_code == 401
                assert not [
                    name for name in self.rate_limit_headers if name in response.headers
                ]

        warnings = [
            record
            for record in caplog.records
            if record.name == "luml.infra.rate_limits"
        ]
        assert [
            (getattr(record, "rate_limit.name"), getattr(record, "rate_limit.count"))
            for record in warnings
        ] == [("signin_failures_per_ip", 61), ("signin_failures_per_ip", 121)]
        assert not any(hasattr(record, "rate_limit.caller_id") for record in warnings)

    async def test_sign_ups_from_one_ip_are_limited_per_hour(
        self, app: FastAPI
    ) -> None:
        with patch(
            "luml.api.auth.auth_handler.handle_signup",
            new_callable=AsyncMock,
            return_value={"detail": "Please confirm your email address"},
        ) as signup:
            for index in range(21):
                response = await request(
                    app,
                    "POST",
                    "/auth/signup",
                    json={"email": f"new{index}@example.com", "password": "password"},
                )
                assert response.status_code == (200 if index < 20 else 429)

        assert signup.await_count == 20
        assert 60 < int(response.headers["Retry-After"]) <= 3600

    @pytest.mark.parametrize("has_account", [True, False])
    async def test_password_reset_requests_for_one_address_are_limited_per_hour(
        self,
        app: FastAPI,
        engine: AsyncEngine,
        new_user: CreateUser,
        monkeypatch: pytest.MonkeyPatch,
        has_account: bool,
    ) -> None:
        repository = UserRepository(engine)
        monkeypatch.setattr(AuthHandler, "_AuthHandler__user_repository", repository)
        sent = AsyncMock()
        monkeypatch.setattr(EmailHandler, "send_password_reset_email", sent)
        if has_account:
            await repository.create_user(new_user)

        codes = []
        for index in range(6):
            response = await request(
                app,
                "POST",
                "/auth/forgot-password",
                ip=f"192.0.2.{index}",
                json={"email": new_user.email},
            )
            codes.append(response.status_code)

        assert codes == [200] * 5 + [429]
        assert 60 < int(response.headers["Retry-After"]) <= 3600
        assert sent.await_count == (5 if has_account else 0)

    @pytest.mark.parametrize(
        ("method", "path", "body", "handler", "result"),
        [
            (
                "POST",
                "/auth/reset-password",
                {"reset_token": "invalid", "new_password": "password"},
                "luml.api.auth.auth_handler.handle_reset_password",
                None,
            ),
            (
                "GET",
                "/auth/change-email/confirm?token=token",
                None,
                "luml.api.auth.auth_handler.handle_confirm_email_change",
                None,
            ),
            (
                "POST",
                "/platform-admin/auth/token",
                {"grant_type": "password", "password": "password"},
                "luml.api.platform_admin.platform_admin_auth_handler.issue_token",
                PlatformAdminToken(access_token="token", expires_in=60),
            ),
        ],
    )
    async def test_link_and_admin_routes_count_every_request_per_ip(
        self,
        app: FastAPI,
        method: str,
        path: str,
        body: dict[str, str] | None,
        handler: str,
        result: PlatformAdminToken | None,
    ) -> None:
        with patch(handler, new_callable=AsyncMock, return_value=result) as handle:
            codes = []
            for index in range(61):
                payload = body and {"email": f"admin{index}@example.com", **body}
                response = await request(app, method, path, json=payload)
                codes.append(response.status_code)

        assert 429 not in codes[:60]
        assert codes[60] == 429
        assert handle.await_count == 60
        assert 0 < int(response.headers["Retry-After"]) <= 60

    @pytest.mark.parametrize(
        ("path", "body", "handler", "window"),
        [
            (
                "/auth/signin",
                {"email": "user@example.com", "password": "wrong-password"},
                "luml.api.auth.auth_handler.handle_signin",
                60,
            ),
            (
                "/auth/signup",
                {"email": "user@example.com", "password": "password"},
                "luml.api.auth.auth_handler.handle_signup",
                3600,
            ),
            (
                "/auth/forgot-password",
                {"email": "user@example.com"},
                "luml.api.auth.auth_handler.send_password_reset_email",
                3600,
            ),
            (
                "/auth/reset-password",
                {"new_password": "password"},
                "luml.api.auth.auth_handler.handle_reset_password",
                60,
            ),
            (
                "/platform-admin/auth/token",
                {
                    "grant_type": "password",
                    "email": "user@example.com",
                    "password": "wrong-password",
                },
                "luml.api.platform_admin.platform_admin_auth_handler.issue_token",
                60,
            ),
        ],
    )
    async def test_email_limit_survives_changing_ip(
        self,
        app: FastAPI,
        path: str,
        body: dict[str, str],
        handler: str,
        window: int,
    ) -> None:
        body = body.copy()
        if path == "/auth/reset-password":
            body["reset_token"] = reset_token()

        with patch(
            handler, new_callable=AsyncMock, side_effect=HTTPException(401)
        ) as handle:
            for index in range(6):
                response = await request(
                    app, "POST", path, ip=f"192.0.2.{index}", json=body
                )
                assert response.status_code == (401 if index < 5 else 429)

        assert handle.await_count == 5
        assert window - 60 < int(response.headers["Retry-After"]) <= window

    async def test_ip_limit_survives_changing_email_and_forwarded_headers(
        self, app: FastAPI
    ) -> None:
        with patch(
            "luml.api.auth.auth_handler.send_password_reset_email",
            new_callable=AsyncMock,
        ) as handle:
            for index in range(21):
                response = await request(
                    app,
                    "POST",
                    "/auth/forgot-password",
                    json={"email": f"user{index}@example.com"},
                    headers={"X-Forwarded-For": f"192.0.2.{index}"},
                )
                assert response.status_code == (200 if index < 20 else 429)

        assert handle.await_count == 20

    @pytest.mark.parametrize("rotate_host", [False, True])
    @pytest.mark.parametrize(("rotate_email", "limit"), [(False, 5), (True, 60)])
    async def test_signin_limits_survive_rotating_malformed_host(
        self,
        app: FastAPI,
        password_check: AsyncMock,
        rotate_host: bool,
        rotate_email: bool,
        limit: int,
    ) -> None:
        for index in range(limit + 1):
            response = await request(
                app,
                "POST",
                "/auth/signin",
                json={
                    "email": f"user{index if rotate_email else 0}@example.com",
                    "password": "wrong-password",
                },
                headers={"Host": f"x/{index}?"} if rotate_host else {},
            )
            assert response.status_code == (401 if index < limit else 429)

        assert password_check.await_count == limit
        assert 0 < int(response.headers["Retry-After"]) <= 60

    @pytest.mark.parametrize(
        ("rotate_client", "limited"), [(False, True), (True, False)]
    )
    async def test_ip_limit_follows_client_ip_header_behind_rotating_proxies(
        self,
        app: FastAPI,
        password_check: AsyncMock,
        monkeypatch: pytest.MonkeyPatch,
        rotate_client: bool,
        limited: bool,
    ) -> None:
        monkeypatch.setattr(config, "CLIENT_IP_HEADER", "do-connecting-ip")
        codes = []
        for index in range(61):
            response = await request(
                app,
                "POST",
                "/auth/signin",
                ip=f"10.0.0.{index % 3}",
                json={"email": f"user{index}@example.com", "password": "wrong"},
                headers={
                    "do-connecting-ip": f"203.0.113.{index if rotate_client else 7}"
                },
            )
            codes.append(response.status_code)

        assert codes[:60] == [401] * 60
        assert codes[60] == (429 if limited else 401)

    async def test_failed_password_checks_lock_one_email_from_every_ip(
        self,
        app: FastAPI,
        password_check: AsyncMock,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        set_limits(monkeypatch, signin_per_email=UNLIMITED)
        for index in range(20):
            response = await sign_in(
                app, "user@example.com", "wrong", ip=f"192.0.2.{index}"
            )
            assert response.status_code == 401

        refused = [
            await sign_in(
                app, "User@Example.com", RIGHT_PASSWORD, ip=f"198.51.100.{index}"
            )
            for index in range(3)
        ]
        other = await sign_in(
            app, "other@example.com", RIGHT_PASSWORD, ip="198.51.100.0"
        )

        assert [response.status_code for response in refused] == [429] * 3
        assert {response.json()["detail"] for response in refused} == {
            "Too many authentication attempts"
        }
        assert all(
            60 < int(response.headers["Retry-After"]) <= 3600 for response in refused
        )
        assert not [
            name
            for response in refused
            for name in self.rate_limit_headers
            if name in response.headers
        ]
        assert other.status_code == 200
        assert password_check.await_count == 21

    async def test_parallel_wrong_passwords_for_one_email_stay_within_its_limit(
        self,
        app: FastAPI,
        password_check: AsyncMock,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        set_limits(monkeypatch, signin_per_email=UNLIMITED)

        responses = await asyncio.gather(
            *(
                sign_in(app, "user@example.com", "wrong", ip=f"192.0.2.{index}")
                for index in range(100)
            )
        )

        codes = [response.status_code for response in responses]
        assert codes.count(401) <= 20
        assert codes.count(401) + codes.count(429) == 100

    async def test_failed_admin_token_grants_and_sign_ins_count_together(
        self,
        app: FastAPI,
        password_check: AsyncMock,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        set_limits(
            monkeypatch,
            signin_per_email=UNLIMITED,
            platform_admin_token_per_email=UNLIMITED,
        )
        with patch(
            "luml.api.platform_admin.platform_admin_auth_handler.issue_token",
            new_callable=AsyncMock,
            side_effect=HTTPException(401, "Invalid email or password"),
        ):
            for index in range(10):
                response = await request(
                    app,
                    "POST",
                    "/platform-admin/auth/token",
                    ip=f"192.0.2.{index}",
                    json={
                        "grant_type": "password",
                        "email": "User@Example.com",
                        "password": "wrong",
                    },
                )
                assert response.status_code == 401
        for index in range(10):
            response = await sign_in(
                app, "user@example.com", "wrong", ip=f"198.51.100.{index}"
            )
            assert response.status_code == 401

        response = await sign_in(
            app, "user@example.com", RIGHT_PASSWORD, ip="203.0.113.1"
        )

        assert response.status_code == 429
        assert password_check.await_count == 10

    @pytest.mark.parametrize(
        ("provider", "oauth_provider"),
        [("google", OAuthGoogleProvider), ("microsoft", OAuthMicrosoftProvider)],
    )
    async def test_failed_callbacks_lock_the_ip_before_the_provider_is_called(
        self, provider: str, oauth_provider: type[OAuthProvider]
    ) -> None:
        async def exchange(client: httpx2.AsyncClient, code: str) -> str:
            if code != "valid-code":
                raise AuthError("Failed to get access token: 400 Bad Request", 503)
            return "provider-token"

        service = AppService()
        with patch.object(
            oauth_provider,
            "exchange_code_for_token",
            new_callable=AsyncMock,
            side_effect=exchange,
        ) as exchanged:
            codes = [
                (
                    await oauth_callback(service, provider, f"made-up-{index}")
                ).status_code
                for index in range(60)
            ]
            refused = await oauth_callback(service, provider, "valid-code")
            other_ip = await oauth_callback(
                service, provider, "made-up", ip="198.51.100.1"
            )

        assert codes == [503] * 60
        assert refused.status_code == 429
        assert refused.json() == {"detail": "Too many requests"}
        assert 0 < int(refused.headers["Retry-After"]) <= 60
        assert other_ip.status_code == 503
        assert exchanged.await_count == 61

    @pytest.mark.parametrize(
        ("provider", "handler"),
        [("google", google_auth_handler), ("microsoft", microsoft_auth_handler)],
    )
    async def test_an_office_signs_in_with_google_or_microsoft_from_one_ip(
        self, provider: str, handler: AuthHandler
    ) -> None:
        service = AppService()
        with patch.object(
            handler,
            "handle_oauth",
            new_callable=AsyncMock,
            return_value=OAuthLogin(
                token=Token(access_token="access", token_type="bearer"),
                user_id=uuid7(),
            ),
        ):
            for _ in range(100):
                response = await oauth_callback(service, provider, "code")
                assert response.status_code == 200

    @pytest.mark.parametrize(
        "session", [ANONYMOUS, SIGNED_IN_USER], ids=["expired-session", "session"]
    )
    async def test_refreshing_one_session_700_times_logs_a_warning_for_its_user(
        self,
        monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture,
        session: Principal,
    ) -> None:
        set_limits(
            monkeypatch,
            browser_session_requests_per_user=RateLimit(
                value=600, window_seconds=60, mode="log-only"
            ),
        )
        tokens = AuthHandler(secret_key=config.AUTH_SECRET_KEY)._create_tokens(
            User(id=USER_ID, email=CALLER_EMAIL, auth_method=AuthProvider.EMAIL)
        )
        service = AppService()

        with (
            patch.object(
                JWTAuthenticationBackend,
                "authenticate",
                new=AsyncMock(return_value=session),
            ),
            patch(
                "luml.api.auth.auth_handler.handle_refresh_token",
                new_callable=AsyncMock,
                return_value=tokens,
            ),
            caplog.at_level(logging.WARNING, logger="luml.infra.rate_limits"),
        ):
            for _ in range(700):
                response = await request(
                    service,
                    "POST",
                    "/auth/refresh",
                    headers={
                        "Cookie": f"refresh_token={tokens.refresh_token}",
                        "Origin": "http://test",
                    },
                )
                assert response.status_code == 200

        assert [
            (
                getattr(record, "rate_limit.name"),
                getattr(record, "rate_limit.count"),
                getattr(record, "rate_limit.caller_id"),
            )
            for record in caplog.records
            if record.name == "luml.infra.rate_limits"
        ] == [("browser_session_requests_per_user", 601, str(USER_ID))]

    async def test_failed_admin_google_logins_lock_the_ip_before_google_is_called(
        self, app: FastAPI, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        async def exchange(
            client: httpx2.AsyncClient, code: str, redirect_uri: str
        ) -> str:
            if code != "valid-code":
                raise AuthError("Failed to get access token: 400 Bad Request", 503)
            return "google-token"

        google = Mock(spec=OAuthGoogleProvider)
        google.exchange_code_for_token.side_effect = exchange
        google.get_user_info.return_value = UserInfo(
            email="admin@example.com", full_name="Admin", email_verified=True
        )
        handler = PlatformAdminAuthHandler(
            PlatformAdminConfig.from_settings(
                config.model_copy(
                    update={
                        "PLATFORM_ADMIN_EMAIL": "admin@example.com",
                        "PLATFORM_ADMIN_AUTH_METHODS": "GOOGLE",
                        "PLATFORM_ADMIN_GOOGLE_REDIRECT_URI": (
                            "https://api.example.com/v1/platform-admin/auth/google/callback"
                        ),
                        "PLATFORM_ADMIN_GOOGLE_HOSTED_DOMAIN": None,
                    }
                )
            ),
            AuthHandler(secret_key=config.AUTH_SECRET_KEY),
            google,
        )
        monkeypatch.setattr(
            "luml.api.platform_admin.platform_admin_auth_handler", handler
        )
        state = parse_qs(
            urlparse(
                handler.google_login_url(53682, code_challenge_for("v" * 43))
            ).query
        )["state"][0]

        async def callback(code: str) -> httpx2.Response:
            return await request(
                app,
                "GET",
                "/platform-admin/auth/google/callback?"
                + urlencode({"state": state, "code": code}),
            )

        signed_in = await callback("valid-code")
        failed = [await callback(f"made-up-{index}") for index in range(60)]
        refused = await callback("valid-code")

        assert signed_in.status_code == 307
        assert "code" in parse_qs(urlparse(signed_in.headers["location"]).query)
        assert {
            (response.status_code, response.headers["location"]) for response in failed
        } == {(307, "http://127.0.0.1:53682/callback?error=access_denied")}
        assert refused.status_code == 429
        assert refused.json() == {"detail": "Too many requests"}
        assert 0 < int(refused.headers["Retry-After"]) <= 60
        assert google.exchange_code_for_token.await_count == 61
