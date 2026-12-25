import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, patch
from uuid import uuid7

import pytest
from httpx2 import ASGITransport, AsyncClient
from luml.handlers.auth import AuthHandler
from luml.handlers.emails import EmailHandler
from luml.models import OrganizationInviteOrm, OrganizationOrm, UserOrm
from luml.repositories.invites import InviteRepository
from luml.repositories.token_blacklist import TokenBlackListRepository
from luml.repositories.users import UserRepository
from luml.schemas.organization import CreateOrganizationInvite, OrgRole
from luml.schemas.user import AuthProvider, CreateUser, User
from luml.service import AppService
from luml.settings import config
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from tests.support.builders import (
    lift_organization_limits,
    set_invite_sent_at,
    set_signed_up_at,
)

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
        AuthHandler, "_AuthHandler__invites_repository", InviteRepository(engine)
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


def legacy_token(new_user: CreateUser, purpose: str, *, issued_ago: int = 0) -> str:
    handler = AuthHandler(secret_key=config.AUTH_SECRET_KEY)
    lifetime = {
        "access": handler.access_token_expire,
        "refresh": handler.refresh_token_expire,
        "password_reset": AuthHandler.password_reset_token_expire,
    }[purpose]
    payload = {"sub": new_user.email, "type": purpose, "jti": str(uuid7())}
    if purpose in {"access", "refresh"}:
        payload["pwh"] = handler._legacy_password_fingerprint(new_user.hashed_password)
    return handler._create_token(payload, lifetime - issued_ago)


class TestLegacyTokens:
    async def test_email_session_is_exchanged_for_an_id_session(
        self, client: AsyncClient, new_user: CreateUser
    ) -> None:
        refresh = legacy_token(new_user, "refresh")
        client.cookies.set(
            "access_token",
            legacy_token(new_user, "access"),
            domain="testserver.local",
        )
        client.cookies.set("refresh_token", refresh, domain="testserver.local")

        response = await client.get("/v1/auth/users/me")
        assert response.status_code == 401
        assert response.json() == {"detail": "Session refresh required"}
        assert (await client.post("/v1/auth/refresh")).status_code == 200
        response = await client.get("/v1/auth/users/me")
        assert response.status_code == 200
        assert response.json()["id"] == str(new_user.id)
        handler = AuthHandler(secret_key=config.AUTH_SECRET_KEY)
        assert handler._verify_token(client.cookies["access_token"])[0] == new_user.id

        response = await client.post(
            "/v1/auth/refresh", headers={"Cookie": f"refresh_token={refresh}"}
        )
        assert response.status_code == 400

    @pytest.mark.parametrize("replaced", [False, True], ids=["same", "replaced"])
    @pytest.mark.parametrize("purpose", ["refresh", "password_reset"])
    async def test_email_token_reaches_only_the_account_it_was_issued_for(
        self,
        client: AsyncClient,
        engine: AsyncEngine,
        new_user: CreateUser,
        purpose: str,
        replaced: bool,
    ) -> None:
        assert new_user.id is not None
        async with AsyncSession(engine) as session, session.begin():
            await session.execute(
                update(UserOrm)
                .where(UserOrm.id == new_user.id)
                .values(created_at=datetime.now(UTC) - timedelta(hours=1))
            )
        token = legacy_token(new_user, purpose, issued_ago=120)
        if replaced:
            repository = UserRepository(engine)
            await repository.delete_user(new_user.id)
            await repository.create_user(new_user.model_copy(update={"id": uuid7()}))

        if purpose == "refresh":
            client.cookies.set("refresh_token", token, domain="testserver.local")
            response = await client.post("/v1/auth/refresh")
        else:
            response = await client.post(
                "/v1/auth/reset-password",
                json={"reset_token": token, "new_password": NEW_PASSWORD},
            )

        assert response.status_code == (400 if replaced else 200)
        if purpose == "password_reset":
            await signin(client, new_user.email, PASSWORD if replaced else NEW_PASSWORD)


class TestExpiredRecords:
    @pytest.mark.parametrize("trigger", ["signin", "refresh"])
    async def test_signing_in_or_refreshing_deletes_expired_invites_and_signups(
        self,
        client: AsyncClient,
        engine: AsyncEngine,
        new_user: CreateUser,
        trigger: str,
    ) -> None:
        assert new_user.id is not None
        users = UserRepository(engine)
        invites = InviteRepository(engine)
        if trigger == "refresh":
            await signin(client, new_user.email, PASSWORD)
        organization = (await users.get_user_organizations(new_user.id))[0]
        await lift_organization_limits(engine, organization.id)
        expired_signup, recent_signup = [
            await users.create_user(
                CreateUser(
                    email=f"{name}-signup@example.com",
                    auth_method=AuthProvider.EMAIL,
                    hashed_password="hashed-password",
                )
            )
            for name in ("expired", "recent")
        ]
        expired_invite, pending_invite = [
            await invites.create_organization_invite(
                CreateOrganizationInvite(
                    email=f"{name}-invite@example.com",
                    role=OrgRole.MEMBER,
                    organization_id=organization.id,
                    invited_by=new_user.id,
                )
            )
            for name in ("expired", "pending")
        ]
        now = datetime.now(UTC)
        await set_signed_up_at(
            engine, expired_signup.id, now - UserRepository.unconfirmed_signup_lifetime
        )
        await set_invite_sent_at(
            engine, expired_invite.id, now - OrganizationInviteOrm.lifetime
        )

        if trigger == "signin":
            await signin(client, new_user.email, PASSWORD)
        else:
            assert (await client.post("/v1/auth/refresh")).status_code == 200

        assert await users.get_user_by_id(expired_signup.id) is None
        assert await users.get_user_by_id(recent_signup.id) is not None
        assert await invites.get_invite(expired_invite.id) is None
        assert await invites.get_invite(pending_invite.id) is not None

    async def test_email_of_an_expired_signup_can_sign_up_again(
        self,
        client: AsyncClient,
        engine: AsyncEngine,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        users = UserRepository(engine)
        send_email = AsyncMock()
        monkeypatch.setattr(EmailHandler, "send_activation_email", send_email)
        stale = await users.create_user(
            CreateUser(
                email="again@example.com",
                auth_method=AuthProvider.EMAIL,
                hashed_password=AuthHandler._get_password_hash(PASSWORD),
            )
        )
        await set_signed_up_at(
            engine,
            stale.id,
            datetime.now(UTC) - UserRepository.unconfirmed_signup_lifetime,
        )

        response = await client.post(
            "/v1/auth/signup",
            json={"email": "again@example.com", "password": NEW_PASSWORD},
        )

        assert response.status_code == 200
        fresh = await users.get_user("again@example.com")
        assert fresh is not None
        assert fresh.id != stale.id
        assert not fresh.email_verified
        assert fresh.hashed_password is not None
        assert AuthHandler._verify_password(NEW_PASSWORD, fresh.hashed_password)
        send_email.assert_awaited_once()
        async with AsyncSession(engine) as session:
            assert (
                await session.scalar(select(func.count()).select_from(OrganizationOrm))
                == 2
            )

    async def test_confirmation_link_of_a_deleted_signup_asks_to_sign_up_again(
        self, client: AsyncClient, engine: AsyncEngine, new_user: CreateUser
    ) -> None:
        users = UserRepository(engine)
        signup = await users.create_user(
            CreateUser(
                email="late@example.com",
                auth_method=AuthProvider.EMAIL,
                hashed_password="hashed-password",
            )
        )
        handler = AuthHandler(secret_key=config.AUTH_SECRET_KEY)
        confirmation_token = handler._generate_email_confirmation_token(signup)
        await set_signed_up_at(
            engine,
            signup.id,
            datetime.now(UTC) - UserRepository.unconfirmed_signup_lifetime,
        )
        await signin(client, new_user.email, PASSWORD)

        response = await client.get(
            "/v1/auth/confirm-email", params={"confirmation_token": confirmation_token}
        )

        assert response.status_code == 400
        assert response.json() == {
            "detail": "This confirmation link is no longer valid. Please sign up again."
        }
