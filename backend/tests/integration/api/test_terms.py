from collections.abc import AsyncIterator
from unittest.mock import AsyncMock
from urllib.parse import parse_qs, urlparse

import pytest
from httpx2 import ASGITransport, AsyncClient
from luml.clients.oauth_providers import OAuthGoogleProvider, OAuthMicrosoftProvider
from luml.handlers.auth import AuthHandler
from luml.handlers.emails import EmailHandler
from luml.models import (
    OrganizationMemberOrm,
    OrganizationOrm,
    TermsAcceptanceOrm,
    UserOrm,
)
from luml.repositories.token_blacklist import TokenBlackListRepository
from luml.repositories.users import UserRepository
from luml.schemas.auth import UserInfo
from luml.service import AppService
from luml.settings import config
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

EMAIL = "newcomer@example.com"
PASSWORD = "original-password"
VERSION = "2026-12-06"
NEXT_VERSION = "2027-03-01"


@pytest.fixture
async def client(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[AsyncClient]:
    monkeypatch.setattr(config, "TERMS_VERSION", VERSION)
    monkeypatch.setattr(config, "TERMS_URL", "https://example.com/terms")
    monkeypatch.setattr(config, "PRIVACY_POLICY_URL", "https://example.com/privacy")
    monkeypatch.setattr(
        AuthHandler, "_AuthHandler__user_repository", UserRepository(engine)
    )
    monkeypatch.setattr(
        AuthHandler,
        "_AuthHandler__token_black_list_repository",
        TokenBlackListRepository(engine),
    )
    monkeypatch.setattr(EmailHandler, "send_activation_email", AsyncMock())
    monkeypatch.setattr("luml.api.auth.limit_auth_attempts", AsyncMock())
    async with AsyncClient(
        transport=ASGITransport(app=AppService()),
        base_url="https://testserver",
        headers={"Origin": "https://testserver"},
    ) as client:
        yield client


async def _sign_up_and_in(
    client: AsyncClient, engine: AsyncEngine, terms_version: str | None
) -> None:
    payload = {"email": EMAIL, "password": PASSWORD}
    if terms_version is not None:
        payload["terms_version"] = terms_version
    response = await client.post("/v1/auth/signup", json=payload)
    assert response.status_code == 200
    async with AsyncSession(engine) as session, session.begin():
        await session.execute(
            update(UserOrm).where(UserOrm.email == EMAIL).values(email_verified=True)
        )
    response = await client.post(
        "/v1/auth/signin", json={"email": EMAIL, "password": PASSWORD}
    )
    assert response.status_code == 200


async def _acceptances(engine: AsyncEngine) -> list[tuple[str, str]]:
    async with AsyncSession(engine) as session:
        rows = await session.execute(
            select(TermsAcceptanceOrm.version, TermsAcceptanceOrm.method).order_by(
                TermsAcceptanceOrm.version
            )
        )
        return [(row.version, row.method) for row in rows]


async def _acceptance_required(client: AsyncClient) -> bool:
    response = await client.get("/v1/auth/users/me")
    assert response.status_code == 200
    return bool(response.json()["terms_acceptance_required"])


async def _accounts(engine: AsyncEngine) -> tuple[int, int]:
    async with AsyncSession(engine) as session:
        users = await session.scalar(select(func.count()).select_from(UserOrm))
        organizations = await session.scalar(
            select(func.count()).select_from(OrganizationOrm)
        )
        return users or 0, organizations or 0


@pytest.fixture(params=["google", "microsoft"])
def provider(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> str:
    client = (
        OAuthGoogleProvider if request.param == "google" else OAuthMicrosoftProvider
    )
    monkeypatch.setattr(
        client, "exchange_code_for_token", AsyncMock(return_value="provider-token")
    )
    monkeypatch.setattr(
        client,
        "get_user_info",
        AsyncMock(
            return_value=UserInfo(
                email=EMAIL, full_name="New Comer", email_verified=True
            )
        ),
    )
    return str(request.param)


async def _provider_callback(client: AsyncClient, provider: str) -> dict[str, str]:
    login = await client.get(f"/v1/auth/{provider}/login")
    assert login.status_code == 307
    state = parse_qs(urlparse(login.headers["location"]).query)["state"][0]
    response = await client.get(
        f"/v1/auth/{provider}/callback", params={"code": "code", "state": state}
    )
    assert response.status_code == 200
    return dict(response.json())


class TestTerms:
    async def test_terms_are_public(self, client: AsyncClient) -> None:
        response = await client.get("/v1/auth/terms")

        assert response.status_code == 200
        assert response.json() == {
            "version": VERSION,
            "terms_url": "https://example.com/terms",
            "privacy_policy_url": "https://example.com/privacy",
        }

    async def test_signup_with_the_accepted_terms_needs_no_further_acceptance(
        self, client: AsyncClient, engine: AsyncEngine
    ) -> None:
        await _sign_up_and_in(client, engine, VERSION)

        assert await _acceptances(engine) == [(VERSION, "signup")]
        assert not await _acceptance_required(client)

    @pytest.mark.parametrize(
        ("accepted_version", "status_code"), [(None, 400), ("2026-01-01", 409)]
    )
    async def test_signup_without_the_current_terms_creates_no_account(
        self,
        client: AsyncClient,
        engine: AsyncEngine,
        accepted_version: str | None,
        status_code: int,
    ) -> None:
        payload = {"email": EMAIL, "password": PASSWORD}
        if accepted_version is not None:
            payload["terms_version"] = accepted_version

        response = await client.post("/v1/auth/signup", json=payload)

        assert response.status_code == status_code
        assert "Terms of Service" in response.json()["detail"]
        assert await _accounts(engine) == (0, 0)
        assert await _acceptances(engine) == []

    async def test_account_from_before_the_terms_is_asked_after_login(
        self, client: AsyncClient, engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(config, "TERMS_VERSION", None)
        await _sign_up_and_in(client, engine, None)
        monkeypatch.setattr(config, "TERMS_VERSION", VERSION)

        assert await _acceptances(engine) == []
        assert await _acceptance_required(client)

        response = await client.post("/v1/auth/terms/accept", json={"version": VERSION})

        assert response.status_code == 200
        assert await _acceptances(engine) == [(VERSION, "prompt")]
        assert not await _acceptance_required(client)

    async def test_new_version_asks_again_and_keeps_the_earlier_acceptance(
        self, client: AsyncClient, engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        await _sign_up_and_in(client, engine, VERSION)
        monkeypatch.setattr(config, "TERMS_VERSION", NEXT_VERSION)

        assert await _acceptance_required(client)
        stale = await client.post("/v1/auth/terms/accept", json={"version": VERSION})
        assert stale.status_code == 409
        assert await _acceptance_required(client)

        response = await client.post(
            "/v1/auth/terms/accept", json={"version": NEXT_VERSION}
        )

        assert response.status_code == 200
        assert await _acceptances(engine) == [
            (VERSION, "signup"),
            (NEXT_VERSION, "prompt"),
        ]
        assert not await _acceptance_required(client)

    async def test_accepting_requires_a_signed_in_user(
        self, client: AsyncClient, engine: AsyncEngine
    ) -> None:
        response = await client.post("/v1/auth/terms/accept", json={"version": VERSION})

        assert response.status_code == 401
        assert await _acceptances(engine) == []

    async def test_deleting_the_account_keeps_its_acceptance(
        self, client: AsyncClient, engine: AsyncEngine
    ) -> None:
        await _sign_up_and_in(client, engine, VERSION)

        response = await client.delete("/v1/auth/users/me")

        assert response.status_code == 200
        assert await _accounts(engine) == (0, 0)
        assert await _acceptances(engine) == [(VERSION, "signup")]

    async def test_provider_signup_creates_the_account_only_after_acceptance(
        self, client: AsyncClient, engine: AsyncEngine, provider: str
    ) -> None:
        pending = await _provider_callback(client, provider)

        assert pending["email"] == EMAIL
        assert await _accounts(engine) == (0, 0)
        assert await _acceptances(engine) == []
        assert "access_token" not in client.cookies
        assert (await client.get("/v1/auth/users/me")).status_code == 401

        response = await client.post(
            f"/v1/auth/{provider}/callback/signup",
            json={"signup_token": pending["signup_token"], "terms_version": VERSION},
        )

        assert response.status_code == 200
        assert await _accounts(engine) == (1, 1)
        assert await _acceptances(engine) == [(VERSION, "signup")]
        assert not await _acceptance_required(client)
        async with AsyncSession(engine) as session:
            user = await session.scalar(select(UserOrm).where(UserOrm.email == EMAIL))
            assert user is not None
            assert (user.auth_method, user.email_verified) == (provider.upper(), True)
            assert response.json()["user_id"] == str(user.id)
            assert (
                await session.scalar(
                    select(OrganizationMemberOrm.role).where(
                        OrganizationMemberOrm.user_id == user.id
                    )
                )
                == "owner"
            )

    async def test_provider_signup_waits_for_the_current_terms_version(
        self, client: AsyncClient, engine: AsyncEngine, provider: str
    ) -> None:
        pending = await _provider_callback(client, provider)

        stale = await client.post(
            f"/v1/auth/{provider}/callback/signup",
            json={
                "signup_token": pending["signup_token"],
                "terms_version": "2026-01-01",
            },
        )

        assert stale.status_code == 409
        assert await _accounts(engine) == (0, 0)
        assert "access_token" not in client.cookies

        response = await client.post(
            f"/v1/auth/{provider}/callback/signup",
            json={"signup_token": pending["signup_token"], "terms_version": VERSION},
        )

        assert response.status_code == 200
        assert await _acceptances(engine) == [(VERSION, "signup")]

    async def test_provider_signup_cannot_be_repeated_or_moved_to_another_provider(
        self, client: AsyncClient, engine: AsyncEngine, provider: str
    ) -> None:
        pending = await _provider_callback(client, provider)
        payload = {"signup_token": pending["signup_token"], "terms_version": VERSION}
        other = "microsoft" if provider == "google" else "google"

        moved = await client.post(f"/v1/auth/{other}/callback/signup", json=payload)
        first = await client.post(f"/v1/auth/{provider}/callback/signup", json=payload)
        client.cookies.clear()
        repeated = await client.post(
            f"/v1/auth/{provider}/callback/signup", json=payload
        )

        assert (moved.status_code, first.status_code) == (400, 200)
        assert repeated.status_code == 409
        assert "already exists" in repeated.json()["detail"]
        assert "access_token" not in client.cookies
        assert await _accounts(engine) == (1, 1)

    async def test_provider_signin_of_an_existing_account_skips_the_terms_step(
        self, client: AsyncClient, engine: AsyncEngine, provider: str
    ) -> None:
        await _sign_up_and_in(client, engine, VERSION)
        client.cookies.clear()

        signed_in = await _provider_callback(client, provider)

        assert "signup_token" not in signed_in
        assert "access_token" in client.cookies
        assert await _accounts(engine) == (1, 1)
        assert not await _acceptance_required(client)

    async def test_provider_takeover_of_an_unconfirmed_signup_asks_the_owner_to_accept(
        self, client: AsyncClient, engine: AsyncEngine, provider: str
    ) -> None:
        response = await client.post(
            "/v1/auth/signup",
            json={"email": EMAIL, "password": PASSWORD, "terms_version": VERSION},
        )
        assert response.status_code == 200
        assert await _acceptances(engine) == [(VERSION, "signup")]

        signed_in = await _provider_callback(client, provider)

        assert "signup_token" not in signed_in
        assert await _accounts(engine) == (1, 1)
        assert await _acceptances(engine) == []
        assert await _acceptance_required(client)

        response = await client.post("/v1/auth/terms/accept", json={"version": VERSION})

        assert response.status_code == 200
        assert await _acceptances(engine) == [(VERSION, "prompt")]
        assert not await _acceptance_required(client)

        client.cookies.clear()
        await _provider_callback(client, provider)

        assert await _acceptances(engine) == [(VERSION, "prompt")]
        assert not await _acceptance_required(client)

    async def test_provider_takeover_discards_the_acceptance_of_a_signup_it_did_not_see(
        self,
        client: AsyncClient,
        engine: AsyncEngine,
        provider: str,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        response = await client.post(
            "/v1/auth/signup",
            json={"email": EMAIL, "password": PASSWORD, "terms_version": VERSION},
        )
        assert response.status_code == 200
        registrant = await UserRepository(engine).get_user(EMAIL)
        assert registrant is not None
        monkeypatch.setattr(
            UserRepository,
            "get_user",
            AsyncMock(
                return_value=registrant.model_copy(update={"email_verified": True})
            ),
        )

        await _provider_callback(client, provider)

        assert await _acceptances(engine) == []
        assert await _acceptance_required(client)
