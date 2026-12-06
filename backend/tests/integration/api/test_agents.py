import asyncio
import hmac
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from uuid import UUID, uuid7

import pytest
from httpx2 import ASGITransport, AsyncClient
from luml.handlers.agents import AgentHandler
from luml.handlers.auth import AuthHandler
from luml.handlers.bucket_secrets import BucketSecretHandler
from luml.handlers.organizations import OrganizationHandler
from luml.handlers.permissions import PermissionsHandler
from luml.models import AgentOrm, OrganizationOrm
from luml.repositories.agents import AgentRepository
from luml.repositories.bucket_secrets import BucketSecretRepository
from luml.repositories.token_blacklist import TokenBlackListRepository
from luml.repositories.users import UserRepository
from luml.schemas.organization import OrganizationMemberCreate, OrgRole
from luml.schemas.user import CreateUser, User
from luml.service import AppService
from luml.settings import config
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from tests.support.builders import create_sibling_organization
from tests.support.seeds import OrganizationFixtureData


def _headers(user: User) -> dict[str, str]:
    token = AuthHandler(config.AUTH_SECRET_KEY)._create_tokens(user).access_token
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
async def client(
    seeded_organization: OrganizationFixtureData, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[AsyncClient]:
    data = seeded_organization
    users = UserRepository(data.engine)
    monkeypatch.setattr(AgentHandler, "_repository", AgentRepository(data.engine))
    monkeypatch.setattr(
        BucketSecretHandler,
        "_BucketSecretHandler__secret_repository",
        BucketSecretRepository(data.engine),
    )
    monkeypatch.setattr(AuthHandler, "_AuthHandler__user_repository", users)
    monkeypatch.setattr(
        AuthHandler,
        "_AuthHandler__token_black_list_repository",
        TokenBlackListRepository(data.engine),
    )
    monkeypatch.setattr(
        OrganizationHandler, "_OrganizationHandler__user_repository", users
    )
    monkeypatch.setattr(
        PermissionsHandler, "_PermissionsHandler__user_repository", users
    )
    async with AsyncClient(
        transport=ASGITransport(app=AppService()),
        base_url="http://test",
        headers=_headers(data.user),
    ) as client:
        yield client


@pytest.fixture
def payload(seeded_organization: OrganizationFixtureData) -> dict[str, str]:
    return {
        "name": "Assistant",
        "character": "lumen",
        "color": "pink",
        "bucket_secret_id": str(seeded_organization.bucket_secret.id),
    }


async def _assert_stored_key(
    engine: AsyncEngine, agent_id: UUID, key: str, *previous_keys: str
) -> None:
    async with AsyncSession(engine) as session:
        result = await session.execute(
            select(AgentOrm.__table__).where(AgentOrm.id == agent_id)
        )
        row = result.mappings().one()
    digest = hmac.digest(config.AUTH_SECRET_KEY.encode(), key.encode(), "sha256").hex()
    assert row["api_key_hash"] == digest
    for plaintext in (key, *previous_keys):
        assert plaintext not in str(dict(row))


async def _switcher_agent_permissions(
    client: AsyncClient, organization_id: UUID
) -> set[str]:
    response = await client.get("/v1/users/me/organizations")
    assert response.status_code == 200
    organization = next(
        org for org in response.json() if org["id"] == str(organization_id)
    )
    return set(organization["permissions"]["agent"])


async def test_admin_creates_and_rotates_one_time_pairing_key(
    client: AsyncClient,
    seeded_organization: OrganizationFixtureData,
    new_user: CreateUser,
    payload: dict[str, str],
) -> None:
    data = seeded_organization
    users = UserRepository(data.engine)
    admin = await users.create_user(new_user.model_copy(update={"email": "admin@x.io"}))
    await users.create_organization_member(
        OrganizationMemberCreate(
            organization_id=data.organization.id, user_id=admin.id, role=OrgRole.ADMIN
        )
    )
    client.headers.update(_headers(admin))
    assert await _switcher_agent_permissions(client, data.organization.id) == {
        "list",
        "create",
        "update",
    }
    path = f"/v1/organizations/{data.organization.id}/agents"
    created = await client.post(path, json=payload)

    assert created.status_code == 201
    assert "no-store" in created.headers["Cache-Control"]
    body = created.json()
    assert set(body) == {"agent", "pairing_key"}
    agent = body["agent"]
    agent_id = UUID(agent["id"])
    assert datetime.fromisoformat(agent["created_at"]).tzinfo is not None
    assert agent == {
        **payload,
        "id": str(agent_id),
        "organization_id": str(data.organization.id),
        "status": "not_paired",
        "harness": None,
        "created_at": agent["created_at"],
    }
    key = body["pairing_key"]
    assert key.startswith("pair_")
    await _assert_stored_key(data.engine, agent_id, key)
    assert (await client.get(path)).json() == [agent]

    regenerated = await client.post(f"{path}/{agent_id}/regenerate-key")
    assert regenerated.status_code == 200
    assert "no-store" in regenerated.headers["Cache-Control"]
    new_key = regenerated.json()["pairing_key"]
    assert new_key.startswith("pair_")
    assert new_key != key
    assert regenerated.json() == {"agent": agent, "pairing_key": new_key}
    await _assert_stored_key(data.engine, agent_id, new_key, key)
    assert (await client.get(path)).json() == [agent]


async def test_only_members_can_list_and_only_admins_or_owners_can_manage(
    client: AsyncClient,
    seeded_organization: OrganizationFixtureData,
    new_user: CreateUser,
    payload: dict[str, str],
) -> None:
    data = seeded_organization
    path = f"/v1/organizations/{data.organization.id}/agents"
    assert await _switcher_agent_permissions(client, data.organization.id) == {
        "list",
        "create",
        "update",
    }
    created = await client.post(path, json=payload)
    assert created.status_code == 201
    agent = created.json()["agent"]
    rotation_path = f"{path}/{agent['id']}/regenerate-key"
    users = UserRepository(data.engine)
    viewer = await users.create_user(
        new_user.model_copy(update={"email": "viewer@x.io"})
    )

    del client.headers["Authorization"]
    for headers, status in [({}, 401), (_headers(viewer), 403)]:
        assert (await client.get(path, headers=headers)).status_code == status
        denied = await client.post(path, json=payload, headers=headers)
        assert denied.status_code == status
        assert (await client.post(rotation_path, headers=headers)).status_code == status

    await users.create_organization_member(
        OrganizationMemberCreate(
            organization_id=data.organization.id, user_id=viewer.id, role=OrgRole.MEMBER
        )
    )
    client.headers.update(_headers(viewer))
    assert await _switcher_agent_permissions(client, data.organization.id) == {"list"}
    listed = await client.get(path)
    assert listed.status_code == 200
    assert listed.json() == [agent]
    assert (await client.post(path, json=payload)).status_code == 403
    assert (await client.post(rotation_path)).status_code == 403
    await _assert_stored_key(
        data.engine, UUID(agent["id"]), created.json()["pairing_key"]
    )


async def test_bucket_and_agent_are_scoped_to_the_addressed_organization(
    client: AsyncClient,
    seeded_organization: OrganizationFixtureData,
    payload: dict[str, str],
) -> None:
    data = seeded_organization
    sibling = await create_sibling_organization(data.engine, data.user.id)
    sibling_path = f"/v1/organizations/{sibling.id}/agents"
    for bucket_id in (str(data.bucket_secret.id), str(uuid7())):
        denied = await client.post(
            sibling_path, json={**payload, "bucket_secret_id": bucket_id}
        )
        assert denied.status_code == 404

    path = f"/v1/organizations/{data.organization.id}/agents"
    created = await client.post(path, json=payload)
    assert created.status_code == 201
    agent = created.json()["agent"]
    assert (await client.get(sibling_path)).json() == []
    for agent_id in (agent["id"], str(uuid7())):
        denied = await client.post(f"{sibling_path}/{agent_id}/regenerate-key")
        assert denied.status_code == 404
    await _assert_stored_key(
        data.engine, UUID(agent["id"]), created.json()["pairing_key"]
    )

    deletion = await client.delete(
        f"/v1/organizations/{data.organization.id}/bucket-secrets/{data.bucket_secret.id}"
    )
    assert deletion.status_code == 409
    assert (await client.get(path)).json() == [agent]
    removed = await client.delete(f"/v1/organizations/{data.organization.id}")
    assert removed.status_code == 204
    async with AsyncSession(data.engine) as session:
        assert await session.get(AgentOrm, UUID(agent["id"])) is None


async def test_agent_fields_and_duplicate_names(
    client: AsyncClient,
    seeded_organization: OrganizationFixtureData,
    payload: dict[str, str],
) -> None:
    data = seeded_organization
    path = f"/v1/organizations/{data.organization.id}/agents"
    for changes in (
        {"name": "   "},
        {"name": "Agent\x00"},
        {"name": "a" * 101},
        {"character": "unknown"},
        {"color": "unknown"},
        {"bucket_secret_id": None},
    ):
        response = await client.post(path, json={**payload, **changes})
        assert response.status_code == 422
    assert (await client.get(path)).json() == []

    async with AsyncSession(data.engine) as session, session.begin():
        await session.execute(
            update(OrganizationOrm)
            .where(OrganizationOrm.id == data.organization.id)
            .values(registered_limit_overrides={"agents": 4})
        )
    avatars = [
        ("orbie", "blue"),
        ("lumen", "pink"),
        ("codie", "gold"),
        ("glimmer", "blue"),
    ]
    for character, color in avatars:
        response = await client.post(
            path, json={**payload, "character": character, "color": color}
        )
        assert response.status_code == 201
    agents = (await client.get(path)).json()
    assert len({agent["id"] for agent in agents}) == 4
    assert {agent["name"] for agent in agents} == {payload["name"]}
    assert {(agent["character"], agent["color"]) for agent in agents} == set(avatars)


async def test_concurrent_adds_share_one_slot_until_the_agent_is_retired(
    client: AsyncClient,
    seeded_organization: OrganizationFixtureData,
    payload: dict[str, str],
) -> None:
    data = seeded_organization
    org_path = f"/v1/organizations/{data.organization.id}"
    path = f"{org_path}/agents"
    responses = await asyncio.gather(
        client.post(path, json=payload), client.post(path, json=payload)
    )
    assert sorted(response.status_code for response in responses) == [201, 409]
    [agent] = (await client.get(path)).json()
    assert agent["status"] == "not_paired"
    usage = (await client.get(org_path)).json()["usage_limits"]
    row = next(row for row in usage if row["name"] == "agents")
    assert (row["used"], row["limit"]) == (1, 1)

    async with AsyncSession(data.engine) as session, session.begin():
        await session.execute(
            update(AgentOrm)
            .where(AgentOrm.id == UUID(agent["id"]))
            .values(retired_at=datetime.now(UTC))
        )
    assert (
        await client.post(f"{path}/{agent['id']}/regenerate-key")
    ).status_code == 409
    usage = (await client.get(org_path)).json()["usage_limits"]
    assert next(row for row in usage if row["name"] == "agents")["used"] == 0
    replacement = await client.post(path, json=payload)
    assert replacement.status_code == 201
    listed = (await client.get(path)).json()
    assert {item["id"]: item["status"] for item in listed} == {
        agent["id"]: "retired",
        replacement.json()["agent"]["id"]: "not_paired",
    }
