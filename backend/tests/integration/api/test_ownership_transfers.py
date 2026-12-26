from collections.abc import AsyncIterator
from unittest.mock import AsyncMock
from uuid import UUID

import pytest
from httpx2 import ASGITransport, AsyncClient, Response
from luml.handlers.ownership_transfers import OwnershipTransferHandler
from luml.infra.security import JWTAuthenticationBackend
from luml.models import AuthUser
from luml.repositories.ownership_transfers import OwnershipTransferRepository
from luml.repositories.users import UserRepository
from luml.schemas.organization import OrganizationMemberCreate, OrgRole
from luml.service import AppService
from starlette.authentication import AuthCredentials

from tests.support.builders import (
    create_sibling_organization,
    lift_organization_limits,
)
from tests.support.seeds import OrganizationWithMembersFixtureData


@pytest.fixture
def authentication(
    seeded_organization_with_members: OrganizationWithMembersFixtureData,
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncMock:
    data = seeded_organization_with_members
    authentication = AsyncMock(
        return_value=(
            AuthCredentials(["authenticated", "jwt"]),
            AuthUser(user_id=data.user.id, email=data.user.email),
        )
    )
    monkeypatch.setattr(JWTAuthenticationBackend, "authenticate", authentication)
    return authentication


@pytest.fixture
def email_handler(monkeypatch: pytest.MonkeyPatch) -> AsyncMock:
    email_handler = AsyncMock()
    monkeypatch.setattr(OwnershipTransferHandler, "email_handler", email_handler)
    return email_handler


@pytest.fixture
async def client(
    seeded_organization_with_members: OrganizationWithMembersFixtureData,
    authentication: AsyncMock,
    email_handler: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncIterator[AsyncClient]:
    monkeypatch.setattr(
        OwnershipTransferHandler,
        "repository",
        OwnershipTransferRepository(seeded_organization_with_members.engine),
    )
    async with AsyncClient(
        transport=ASGITransport(app=AppService()), base_url="http://test"
    ) as client:
        yield client


async def request_transfer(
    client: AsyncClient, organization_id: UUID, member_id: UUID
) -> Response:
    return await client.post(
        f"/v1/organizations/{organization_id}/ownership-transfers",
        json={"member_id": str(member_id)},
    )


async def cancel_transfer(
    client: AsyncClient, organization_id: UUID, request: Response
) -> None:
    response = await client.post(
        f"/v1/organizations/{organization_id}/ownership-transfers/"
        f"{request.json()['id']}/cancel"
    )
    assert response.status_code == 200


async def pending_transfer(client: AsyncClient, organization_id: UUID) -> object:
    response = await client.get(
        f"/v1/organizations/{organization_id}/ownership-transfers/pending"
    )
    assert response.status_code == 200
    return response.json()


async def test_request_and_member_acceptance_end_to_end(
    seeded_organization_with_members: OrganizationWithMembersFixtureData,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    data = seeded_organization_with_members
    recipient = data.members[1]
    auth = AsyncMock(
        return_value=(
            AuthCredentials(["authenticated", "jwt"]),
            AuthUser(user_id=data.user.id, email=data.user.email),
        )
    )
    monkeypatch.setattr(JWTAuthenticationBackend, "authenticate", auth)
    monkeypatch.setattr(
        OwnershipTransferHandler, "repository", OwnershipTransferRepository(data.engine)
    )
    email = AsyncMock()
    monkeypatch.setattr(OwnershipTransferHandler, "email_handler", email)
    async with AsyncClient(
        transport=ASGITransport(app=AppService()), base_url="http://test"
    ) as client:
        response = await client.post(
            f"/v1/organizations/{data.organization.id}/ownership-transfers",
            json={"member_id": str(recipient.id)},
        )
        assert response.status_code == 200
        request_id = response.json()["id"]
        email.send_ownership_transfer_email.assert_awaited_once()
        users = UserRepository(data.engine)
        assert (
            await users.get_organization_member_role(data.organization.id, data.user.id)
            == OrgRole.OWNER
        )
        auth.return_value = (
            AuthCredentials(["authenticated", "jwt"]),
            AuthUser(user_id=recipient.user.id, email=recipient.user.email),
        )
        response = await client.get("/v1/users/me/invitations/ownership-transfers")
        assert [item["id"] for item in response.json()] == [request_id]
        response = await client.post(
            f"/v1/users/me/invitations/ownership-transfers/{data.organization.id}/{request_id}/accept"
        )
        assert response.status_code == 200
        assert (
            await users.get_organization_member_role(
                data.organization.id, recipient.user.id
            )
            == OrgRole.OWNER
        )
        assert email.send_ownership_transfer_email.await_count == 2
        auth.return_value = (
            AuthCredentials(["authenticated", "jwt"]),
            AuthUser(user_id=data.user.id, email=data.user.email),
        )
        response = await client.post(
            f"/v1/organizations/{data.organization.id}/ownership-transfer-notices/read"
        )
        assert [item["status"] for item in response.json()] == ["accepted"]
        response = await client.post(
            f"/v1/organizations/{data.organization.id}/ownership-transfer-notices/read"
        )
        assert response.json() == []


async def test_an_organization_requests_twenty_ownership_transfers_an_hour(
    client: AsyncClient,
    email_handler: AsyncMock,
    seeded_organization_with_members: OrganizationWithMembersFixtureData,
) -> None:
    data = seeded_organization_with_members
    recipients = data.members[1:]

    codes = []
    for index in range(21):
        response = await request_transfer(
            client, data.organization.id, recipients[index % len(recipients)].id
        )
        codes.append(response.status_code)
        if response.status_code == 200:
            await cancel_transfer(client, data.organization.id, response)

    assert codes == [200] * 20 + [429]
    assert response.json() == {"detail": "Too many requests"}
    assert 60 < int(response.headers["Retry-After"]) <= 3600
    assert (
        response.headers["X-RateLimit-Limit"],
        response.headers["X-RateLimit-Remaining"],
    ) == ("20", "0")
    assert email_handler.send_ownership_transfer_email.await_count == 20
    assert await pending_transfer(client, data.organization.id) is None


async def test_a_member_gets_three_transfer_requests_an_hour_across_organizations(
    client: AsyncClient,
    email_handler: AsyncMock,
    seeded_organization_with_members: OrganizationWithMembersFixtureData,
) -> None:
    data = seeded_organization_with_members
    recipient = data.members[1]
    other = await create_sibling_organization(data.engine, data.user.id)
    await lift_organization_limits(data.engine, other.id)
    membership = await UserRepository(data.engine).create_organization_member(
        OrganizationMemberCreate(
            user_id=recipient.user.id, organization_id=other.id, role=OrgRole.MEMBER
        )
    )

    for _ in range(3):
        response = await request_transfer(client, data.organization.id, recipient.id)
        assert response.status_code == 200
        await cancel_transfer(client, data.organization.id, response)
    refused = await request_transfer(client, other.id, membership.id)
    another = await request_transfer(client, data.organization.id, data.members[2].id)

    assert refused.status_code == 429
    assert refused.json() == {"detail": "Too many requests"}
    assert 60 < int(refused.headers["Retry-After"]) <= 3600
    assert (
        refused.headers["X-RateLimit-Limit"],
        refused.headers["X-RateLimit-Remaining"],
    ) == ("20", "20")
    assert await pending_transfer(client, other.id) is None
    assert another.status_code == 200
    assert email_handler.send_ownership_transfer_email.await_count == 4


async def test_refused_ownership_transfer_requests_count_for_no_one(
    client: AsyncClient,
    authentication: AsyncMock,
    email_handler: AsyncMock,
    seeded_organization_with_members: OrganizationWithMembersFixtureData,
) -> None:
    data = seeded_organization_with_members
    recipient, member = data.members[1], data.members[2]
    owner = authentication.return_value
    authentication.return_value = (
        AuthCredentials(["authenticated", "jwt"]),
        AuthUser(user_id=member.user.id, email=member.user.email),
    )
    for _ in range(5):
        response = await request_transfer(client, data.organization.id, recipient.id)
        assert response.status_code == 403
        assert "X-RateLimit-Remaining" not in response.headers
    authentication.return_value = owner

    responses = []
    for _ in range(4):
        response = await request_transfer(client, data.organization.id, recipient.id)
        responses.append(response)
        if response.status_code == 200:
            pending = await request_transfer(client, data.organization.id, member.id)
            assert pending.status_code == 409
            await cancel_transfer(client, data.organization.id, response)

    assert [response.status_code for response in responses] == [200] * 3 + [429]
    assert [
        (
            response.headers["X-RateLimit-Limit"],
            response.headers["X-RateLimit-Remaining"],
        )
        for response in responses
    ] == [("20", remaining) for remaining in ("19", "18", "17", "17")]
    assert email_handler.send_ownership_transfer_email.await_count == 3
