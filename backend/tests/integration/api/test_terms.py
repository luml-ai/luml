from collections.abc import AsyncIterator
from unittest.mock import AsyncMock

import pytest
from httpx2 import ASGITransport, AsyncClient
from luml.handlers.auth import AuthHandler
from luml.handlers.emails import EmailHandler
from luml.models import TermsAcceptanceOrm, UserOrm
from luml.repositories.token_blacklist import TokenBlackListRepository
from luml.repositories.users import UserRepository
from luml.service import AppService
from luml.settings import config
from sqlalchemy import select, update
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


class TestTerms:
    async def test_terms_are_public(self, client: AsyncClient) -> None:
        response = await client.get("/v1/auth/terms")

        assert response.status_code == 200
        assert response.json() == {
            "version": VERSION,
            "terms_url": "https://example.com/terms",
            "privacy_policy_url": "https://example.com/privacy",
        }

    async def test_signup_that_showed_the_terms_needs_no_further_acceptance(
        self, client: AsyncClient, engine: AsyncEngine
    ) -> None:
        await _sign_up_and_in(client, engine, VERSION)

        assert await _acceptances(engine) == [(VERSION, "signup")]
        assert not await _acceptance_required(client)

    @pytest.mark.parametrize("shown_version", [None, "2026-01-01"])
    async def test_signup_that_did_not_show_the_current_terms_is_asked_after_login(
        self, client: AsyncClient, engine: AsyncEngine, shown_version: str | None
    ) -> None:
        await _sign_up_and_in(client, engine, shown_version)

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
