import asyncio
from collections.abc import AsyncIterator
from unittest.mock import patch
from uuid import uuid7

import pytest
from httpx2 import ASGITransport, AsyncClient
from luml.handlers.auth import AuthHandler
from luml.repositories.token_blacklist import TokenBlackListRepository
from luml.repositories.users import UserRepository
from luml.schemas.user import CreateUser, User
from luml.service import AppService
from luml.settings import RateLimit, config
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.support.rate_limits import UNLIMITED, set_limits

PASSWORD = "original-password"
NEW_PASSWORD = "replacement-password"


@pytest.fixture
async def client(
    engine: AsyncEngine, new_user: CreateUser, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[AsyncClient]:
    new_user.id = uuid7()
    new_user.hashed_password = AuthHandler._get_password_hash(PASSWORD)
    new_user.email_verified = True
    await UserRepository(engine).create_user(new_user)
    monkeypatch.setattr(
        AuthHandler, "_AuthHandler__user_repository", UserRepository(engine)
    )
    monkeypatch.setattr(
        AuthHandler,
        "_AuthHandler__token_black_list_repository",
        TokenBlackListRepository(engine),
    )
    async with AsyncClient(
        transport=ASGITransport(app=AppService()),
        base_url="https://testserver",
        headers={"Origin": "https://testserver"},
    ) as client:
        yield client


def stored(new_user: CreateUser) -> User:
    return User.model_validate(new_user.model_dump())


async def signin(client: AsyncClient, email: str, password: str) -> tuple[str, str]:
    response = await client.post(
        "/v1/auth/signin", json={"email": email, "password": password}
    )
    assert response.status_code == 200
    return client.cookies["access_token"], client.cookies["refresh_token"]


class TestSessionRecovery:
    @pytest.mark.parametrize("access_cookie", ["missing", "expired", "invalid"])
    async def test_session_check_recovers_with_valid_refresh_cookie(
        self, client: AsyncClient, new_user: CreateUser, access_cookie: str
    ) -> None:
        _, refresh = await signin(client, new_user.email, PASSWORD)
        client.cookies.delete("access_token")
        if access_cookie == "expired":
            expired = AuthHandler(
                secret_key=config.AUTH_SECRET_KEY, access_token_expire=-1
            )._create_tokens(stored(new_user))
            client.cookies.set(
                "access_token", expired.access_token, domain="testserver.local"
            )
        elif access_cookie == "invalid":
            client.cookies.set(
                "access_token", "invalid-access-token", domain="testserver.local"
            )

        response = await client.get("/v1/auth/users/me")

        assert response.status_code == 401
        assert response.json() == {"detail": "Session refresh required"}
        response = await client.post("/v1/auth/refresh")
        assert response.status_code == 200
        assert client.cookies["refresh_token"] != refresh
        response = await client.get("/v1/auth/users/me")
        assert response.status_code == 200
        assert response.json()["email"] == new_user.email

    async def test_failed_refresh_drops_a_revoked_session(
        self, client: AsyncClient, new_user: CreateUser
    ) -> None:
        _, refresh = await signin(client, new_user.email, PASSWORD)
        response = await client.post(
            "/v1/auth/change-password",
            json={"current_password": PASSWORD, "new_password": NEW_PASSWORD},
        )
        assert response.status_code == 200
        client.cookies.clear()
        client.cookies.set("refresh_token", refresh, domain="testserver.local")

        response = await client.get("/v1/auth/users/me")
        assert response.json() == {"detail": "Session refresh required"}
        response = await client.post("/v1/auth/refresh")

        assert response.status_code == 400
        assert response.json() == {"detail": "Token has been revoked"}
        assert "refresh_token" not in client.cookies
        response = await client.get("/v1/auth/users/me")
        assert response.status_code == 401
        assert response.json() == {"detail": "Not authenticated"}

    async def test_losing_a_concurrent_refresh_keeps_the_rotated_session(
        self, client: AsyncClient, new_user: CreateUser
    ) -> None:
        _, refresh = await signin(client, new_user.email, PASSWORD)
        assert (await client.post("/v1/auth/refresh")).status_code == 200
        rotated = client.cookies["refresh_token"]

        response = await client.post(
            "/v1/auth/refresh", headers={"Cookie": f"refresh_token={refresh}"}
        )

        assert response.status_code == 400
        assert response.json() == {"detail": "Token has been revoked"}
        assert response.headers.get_list("set-cookie") == []
        assert client.cookies["refresh_token"] == rotated
        assert (await client.get("/v1/auth/users/me")).status_code == 200
        assert (await client.post("/v1/auth/refresh")).status_code == 200


class TestPasswordSecurity:
    @pytest.mark.parametrize("reset", [False, True], ids=["change", "reset"])
    async def test_password_update_revokes_all_old_sessions(
        self, client: AsyncClient, new_user: CreateUser, reset: bool
    ) -> None:
        access, refresh = await signin(client, new_user.email, PASSWORD)
        handler = AuthHandler(
            secret_key=config.AUTH_SECRET_KEY,
            access_token_expire=3600,
            refresh_token_expire=7200,
        )
        other_sessions = handler._create_tokens(stored(new_user))
        if reset:
            response = await client.post(
                "/v1/auth/reset-password",
                json={
                    "reset_token": handler._generate_password_reset_token(
                        stored(new_user)
                    ),
                    "new_password": NEW_PASSWORD,
                },
            )
        else:
            response = await client.post(
                "/v1/auth/change-password",
                json={"current_password": PASSWORD, "new_password": NEW_PASSWORD},
            )
        assert response.status_code == 200

        if reset:
            assert (await client.get("/v1/auth/users/me")).status_code == 401
        else:
            assert client.cookies["access_token"] != access
            assert client.cookies["refresh_token"] != refresh
            assert (await client.get("/v1/auth/users/me")).status_code == 200
            assert (await client.post("/v1/auth/refresh")).status_code == 200
        for token in [access, other_sessions.access_token]:
            response = await client.get(
                "/v1/auth/users/me", headers={"Authorization": f"Bearer {token}"}
            )
            assert response.status_code == 401
        for refresh_token in [refresh, other_sessions.refresh_token]:
            assert refresh_token
            client.cookies.clear()
            client.cookies.set("refresh_token", refresh_token)
            response = await client.post("/v1/auth/refresh")
            assert response.status_code == 400

        client.cookies.clear()
        await signin(client, new_user.email, NEW_PASSWORD)
        assert (await client.get("/v1/auth/users/me")).status_code == 200
        assert (await client.post("/v1/auth/refresh")).status_code == 200

    async def test_reset_token_cannot_be_reused(
        self, client: AsyncClient, new_user: CreateUser
    ) -> None:
        token = AuthHandler(
            secret_key=config.AUTH_SECRET_KEY
        )._generate_password_reset_token(stored(new_user))
        response = await client.post(
            "/v1/auth/reset-password",
            json={"reset_token": token, "new_password": NEW_PASSWORD},
        )
        assert response.status_code == 200
        response = await client.post(
            "/v1/auth/reset-password",
            json={"reset_token": token, "new_password": "another-password"},
        )
        assert response.status_code == 400
        await signin(client, new_user.email, NEW_PASSWORD)

    async def test_concurrent_reset_token_use_only_succeeds_once(
        self, client: AsyncClient, new_user: CreateUser
    ) -> None:
        token = AuthHandler(
            secret_key=config.AUTH_SECRET_KEY
        )._generate_password_reset_token(stored(new_user))
        responses = await asyncio.gather(
            *(
                client.post(
                    "/v1/auth/reset-password",
                    json={"reset_token": token, "new_password": password},
                )
                for password in [NEW_PASSWORD, "another-password"]
            )
        )
        assert sorted(response.status_code for response in responses) == [200, 400]
        winner = [NEW_PASSWORD, "another-password"][
            next(
                i for i, response in enumerate(responses) if response.status_code == 200
            )
        ]
        await signin(client, new_user.email, winner)

    async def test_profile_cannot_change_password(
        self, client: AsyncClient, new_user: CreateUser
    ) -> None:
        await signin(client, new_user.email, PASSWORD)
        response = await client.patch(
            "/v1/auth/users/me", json={"password": NEW_PASSWORD}
        )
        assert response.status_code == 422
        await signin(client, new_user.email, PASSWORD)

    @pytest.mark.parametrize("current", [None, "incorrect-password"])
    async def test_change_requires_correct_current_password(
        self, client: AsyncClient, new_user: CreateUser, current: str | None
    ) -> None:
        await signin(client, new_user.email, PASSWORD)
        payload = {"new_password": NEW_PASSWORD}
        if current is not None:
            payload["current_password"] = current
        response = await client.post("/v1/auth/change-password", json=payload)
        assert response.status_code == (422 if current is None else 400)
        assert (await client.get("/v1/auth/users/me")).status_code == 200
        await signin(client, new_user.email, PASSWORD)

    async def test_sixth_password_change_within_a_minute_is_refused(
        self, client: AsyncClient, new_user: CreateUser
    ) -> None:
        await signin(client, new_user.email, PASSWORD)
        attempts = [
            ("incorrect-password", NEW_PASSWORD),
            (PASSWORD, NEW_PASSWORD),
            ("incorrect-password", "another-password"),
            ("incorrect-password", "another-password"),
            ("incorrect-password", "another-password"),
            (NEW_PASSWORD, "another-password"),
        ]
        responses = [
            await client.post(
                "/v1/auth/change-password",
                json={"current_password": current, "new_password": new},
            )
            for current, new in attempts
        ]

        assert [response.status_code for response in responses] == [
            400,
            200,
            400,
            400,
            400,
            429,
        ]
        assert responses[-1].json() == {"detail": "Too many requests"}
        assert 0 < int(responses[-1].headers["Retry-After"]) <= 60
        assert [
            (
                response.headers["X-RateLimit-Limit"],
                response.headers["X-RateLimit-Remaining"],
            )
            for response in responses
        ] == [("5", remaining) for remaining in ("4", "3", "2", "1", "0", "0")]
        client.cookies.clear()
        await signin(client, new_user.email, NEW_PASSWORD)

    async def test_failed_sign_ins_and_password_changes_count_together(
        self,
        client: AsyncClient,
        new_user: CreateUser,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        set_limits(
            monkeypatch, signin_per_email=UNLIMITED, password_change_per_user=UNLIMITED
        )
        await signin(client, new_user.email, PASSWORD)
        for _ in range(10):
            response = await client.post(
                "/v1/auth/signin",
                json={"email": new_user.email, "password": "incorrect-password"},
            )
            assert response.status_code == 401
        for _ in range(10):
            response = await client.post(
                "/v1/auth/change-password",
                json={
                    "current_password": "incorrect-password",
                    "new_password": NEW_PASSWORD,
                },
            )
            assert response.status_code == 400

        refused = await client.post(
            "/v1/auth/signin", json={"email": new_user.email, "password": PASSWORD}
        )
        change = await client.post(
            "/v1/auth/change-password",
            json={"current_password": PASSWORD, "new_password": NEW_PASSWORD},
        )

        assert refused.status_code == 429
        assert refused.json() == {"detail": "Too many authentication attempts"}
        assert 60 < int(refused.headers["Retry-After"]) <= 3600
        assert change.status_code == 429
        assert change.json() == {"detail": "Too many requests"}
        assert 60 < int(change.headers["Retry-After"]) <= 3600
        assert (await client.get("/v1/auth/users/me")).status_code == 200

    async def test_a_password_reset_lets_the_locked_out_owner_sign_in_at_once(
        self,
        client: AsyncClient,
        new_user: CreateUser,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        set_limits(monkeypatch, signin_per_email=UNLIMITED)
        for _ in range(20):
            response = await client.post(
                "/v1/auth/signin",
                json={"email": new_user.email, "password": "incorrect-password"},
            )
            assert response.status_code == 401
        invalid_reset = await client.post(
            "/v1/auth/reset-password",
            json={"reset_token": "invalid", "new_password": NEW_PASSWORD},
        )
        assert invalid_reset.status_code == 400
        response = await client.post(
            "/v1/auth/signin", json={"email": new_user.email, "password": PASSWORD}
        )
        assert response.status_code == 429

        response = await client.post(
            "/v1/auth/reset-password",
            json={
                "reset_token": AuthHandler(
                    secret_key=config.AUTH_SECRET_KEY
                )._generate_password_reset_token(stored(new_user)),
                "new_password": NEW_PASSWORD,
            },
        )

        assert response.status_code == 200
        await signin(client, new_user.email, NEW_PASSWORD)

    async def test_a_password_reset_lets_the_owner_in_after_five_sign_ins_a_minute(
        self, client: AsyncClient, new_user: CreateUser
    ) -> None:
        for _ in range(5):
            response = await client.post(
                "/v1/auth/signin",
                json={"email": new_user.email, "password": "incorrect-password"},
            )
            assert response.status_code == 401
        response = await client.post(
            "/v1/auth/signin", json={"email": new_user.email, "password": PASSWORD}
        )
        assert response.status_code == 429

        response = await client.post(
            "/v1/auth/reset-password",
            json={
                "reset_token": AuthHandler(
                    secret_key=config.AUTH_SECRET_KEY
                )._generate_password_reset_token(stored(new_user)),
                "new_password": NEW_PASSWORD,
            },
        )

        assert response.status_code == 200
        await signin(client, new_user.email, NEW_PASSWORD)

    async def test_password_changes_with_the_right_current_password_are_no_failures(
        self,
        client: AsyncClient,
        new_user: CreateUser,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        set_limits(
            monkeypatch,
            password_change_per_user=UNLIMITED,
            password_failures_per_email=RateLimit(
                value=1, window_seconds=3600, mode="enforced"
            ),
        )
        await signin(client, new_user.email, PASSWORD)
        passwords = [PASSWORD, NEW_PASSWORD, PASSWORD, NEW_PASSWORD]

        for current, new in zip(passwords, passwords[1:], strict=False):
            response = await client.post(
                "/v1/auth/change-password",
                json={"current_password": current, "new_password": new},
            )
            assert response.status_code == 200
        wrong = await client.post(
            "/v1/auth/signin",
            json={"email": new_user.email, "password": "incorrect-password"},
        )

        assert wrong.status_code == 401

    async def test_failed_password_write_does_not_consume_reset_token(
        self, client: AsyncClient, new_user: CreateUser
    ) -> None:
        token = AuthHandler(
            secret_key=config.AUTH_SECRET_KEY
        )._generate_password_reset_token(stored(new_user))
        payload = {"reset_token": token, "new_password": NEW_PASSWORD}
        with (
            patch(
                "luml.repositories.users.update",
                side_effect=RuntimeError("write failed"),
            ),
            pytest.raises(RuntimeError, match="write failed"),
        ):
            await client.post("/v1/auth/reset-password", json=payload)

        response = await client.post("/v1/auth/reset-password", json=payload)
        assert response.status_code == 200
        await signin(client, new_user.email, NEW_PASSWORD)


def email_subject_token(new_user: CreateUser, purpose: str) -> str:
    handler = AuthHandler(secret_key=config.AUTH_SECRET_KEY)
    lifetime = {
        "access": handler.access_token_expire,
        "refresh": handler.refresh_token_expire,
        "password_reset": AuthHandler.password_reset_token_expire,
    }[purpose]
    return handler._create_token(
        {"sub": new_user.email, "type": purpose, "jti": str(uuid7())}, lifetime
    )


class TestEmailSubjectTokens:
    async def test_email_session_ends_with_a_sign_out(
        self, client: AsyncClient, new_user: CreateUser
    ) -> None:
        client.cookies.set(
            "access_token",
            email_subject_token(new_user, "access"),
            domain="testserver.local",
        )
        client.cookies.set(
            "refresh_token",
            email_subject_token(new_user, "refresh"),
            domain="testserver.local",
        )

        response = await client.get("/v1/auth/users/me")
        assert response.status_code == 401
        assert response.json() == {"detail": "Session refresh required"}
        response = await client.post("/v1/auth/refresh")

        assert response.status_code == 400
        assert response.json() == {"detail": "Token has been revoked"}
        assert "access_token" not in client.cookies
        assert "refresh_token" not in client.cookies

    async def test_email_reset_link_does_not_change_the_password(
        self, client: AsyncClient, new_user: CreateUser
    ) -> None:
        response = await client.post(
            "/v1/auth/reset-password",
            json={
                "reset_token": email_subject_token(new_user, "password_reset"),
                "new_password": NEW_PASSWORD,
            },
        )

        assert response.status_code == 400
        await signin(client, new_user.email, PASSWORD)
