import asyncio
import hashlib
import hmac
import os
import socket
import sys
from base64 import urlsafe_b64encode
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta, tzinfo
from pathlib import Path
from unittest.mock import AsyncMock, Mock
from uuid import UUID, uuid7
from zipfile import ZipFile

import pytest
import uvicorn
from fastapi import FastAPI, Request, Response
from httpx2 import URL, ASGITransport, AsyncClient, AsyncHTTPTransport, ReadTimeout
from luml.api import agents as agent_api
from luml.handlers.agents import AgentHandler
from luml.handlers.api_keys import APIKeyHandler
from luml.handlers.artifacts import ArtifactHandler
from luml.handlers.auth import AuthHandler
from luml.handlers.bucket_secrets import BucketSecretHandler
from luml.handlers.organizations import OrganizationHandler
from luml.handlers.permissions import PermissionsHandler
from luml.handlers.relay_worker import RelayWorkerHandler
from luml.handlers.skills import SkillHandler
from luml.infra.agent_gateway import pairing_fingerprint
from luml.infra.agent_transports import ONLINE_WINDOW
from luml.infra.encryption import encrypt
from luml.infra.exceptions import NotFoundError
from luml.models import (
    AgentMessageOrm,
    AgentOrm,
    BucketSecretOrm,
    OrbitOrm,
    OrganizationOrm,
    UserOrm,
)
from luml.repositories import agent_messages
from luml.repositories.agent_messages import AgentMessageQueue, MessageType
from luml.repositories.agent_secrets import AgentSecretRepository
from luml.repositories.agent_work import AgentWorkRepository
from luml.repositories.agents import AgentRepository
from luml.repositories.base import RepositoryBase
from luml.repositories.bucket_secrets import BucketSecretRepository
from luml.repositories.orbits import OrbitRepository
from luml.repositories.relays import RelayRepository
from luml.repositories.skills import SkillRepository
from luml.repositories.token_blacklist import TokenBlackListRepository
from luml.repositories.users import UserRepository
from luml.schemas.agent_message import MessageOutcome
from luml.schemas.bucket_secrets import BucketType
from luml.schemas.orbit import (
    OrbitCreateIn,
    OrbitMemberCreate,
    OrbitMemberCreateSimple,
    OrbitRole,
)
from luml.schemas.organization import OrganizationMemberCreate, OrgRole
from luml.schemas.relay import SessionTokenValidateIn
from luml.schemas.storage import S3UploadDetails
from luml.schemas.user import CreateUser, User
from luml.service import AppService
from luml.settings import config
from pydantic import JsonValue, SecretStr
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession
from starlette.middleware.base import RequestResponseEndpoint
from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import ConnectionClosed, InvalidStatus

from tests.support.builders import create_sibling_organization
from tests.support.live_sessions import create_relay
from tests.support.relays import add_organization_user
from tests.support.seeds import (
    CollectionFixtureData,
    OrbitFixtureData,
    OrganizationFixtureData,
    SatelliteFixtureData,
)

MOCK_DECLARATION: dict[str, JsonValue] = {
    "harness": "mock",
    "llm": "mock model",
    "client_version": "1",
    "capabilities": {"memory": {"version": 1}},
}
ADMIN_PERMISSIONS = [
    "edit",
    "role",
    "memory",
    "own_skills",
    "own_secrets",
    "pair",
    "update_client",
    "orbits",
    "retire",
    "delete",
]


def _headers(user: User) -> dict[str, str]:
    token = AuthHandler(config.AUTH_SECRET_KEY)._create_tokens(user).access_token
    return {"Authorization": f"Bearer {token}"}


@asynccontextmanager
async def another_instance() -> AsyncGenerator[AsyncClient]:
    async with AsyncClient(
        transport=ASGITransport(app=AppService()), base_url="http://test"
    ) as client:
        yield client


@pytest.fixture
def app(
    seeded_organization: OrganizationFixtureData, monkeypatch: pytest.MonkeyPatch
) -> AppService:
    data = seeded_organization
    users = UserRepository(data.engine)
    monkeypatch.setattr(AgentHandler, "_repository", AgentRepository(data.engine))
    monkeypatch.setattr(AgentHandler, "_secrets", AgentSecretRepository(data.engine))
    monkeypatch.setattr(
        SkillHandler, "_SkillHandler__repository", SkillRepository(data.engine)
    )
    monkeypatch.setattr(agent_api, "message_queue", AgentMessageQueue(data.engine))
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
    return AppService()


@pytest.fixture
async def client(
    app: AppService, seeded_organization: OrganizationFixtureData
) -> AsyncIterator[AsyncClient]:
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
        headers=_headers(seeded_organization.user),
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
        "read",
        "create",
        "update",
        "delete",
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
        "llm": None,
        "client_version": None,
        "client_update": None,
        "capabilities": {},
        "paired_at": None,
        "last_seen_at": None,
        "created_at": agent["created_at"],
        "level": "organization",
        "owner_id": None,
        "owner_name": None,
        "permissions": ADMIN_PERMISSIONS,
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
        "read",
        "create",
        "update",
        "delete",
    }
    created = await client.post(path, json=payload)
    assert created.status_code == 201
    agent = created.json()["agent"]
    profile = f"{path}/{agent['id']}"
    mutation_requests = [
        ("POST", profile + "/regenerate-key", None),
        ("POST", profile + "/re-pair", None),
        ("POST", profile + "/retire", None),
        ("PATCH", profile, {"name": "Changed"}),
        ("PATCH", profile, {"role": "Instructions"}),
        ("GET", profile + "/role", None),
        ("DELETE", profile, None),
    ]
    users = UserRepository(data.engine)
    viewer = await users.create_user(
        new_user.model_copy(update={"email": "viewer@x.io"})
    )

    del client.headers["Authorization"]
    for headers, status in [({}, 401), (_headers(viewer), 403)]:
        assert (await client.get(path, headers=headers)).status_code == status
        denied = await client.post(path, json=payload, headers=headers)
        assert denied.status_code == status
        assert (await client.get(profile, headers=headers)).status_code == status
        for method, url, body in mutation_requests:
            denied = await client.request(method, url, json=body, headers=headers)
            assert denied.status_code == status

    await users.create_organization_member(
        OrganizationMemberCreate(
            organization_id=data.organization.id, user_id=viewer.id, role=OrgRole.MEMBER
        )
    )
    client.headers.update(_headers(viewer))
    assert await _switcher_agent_permissions(client, data.organization.id) == {
        "list",
        "read",
    }
    listed = await client.get(path)
    assert listed.status_code == 200
    read_only = {**agent, "permissions": []}
    assert listed.json() == [read_only]
    assert (await client.post(path, json=payload)).status_code == 403
    assert (await client.get(profile)).json() == read_only
    for method, url, body in mutation_requests:
        assert (await client.request(method, url, json=body)).status_code == 403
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
        profile = f"{sibling_path}/{agent_id}"
        for suffix in ("regenerate-key", "re-pair", "retire"):
            assert (await client.post(f"{profile}/{suffix}")).status_code == 404
        assert (await client.get(profile)).status_code == 404
        assert (await client.get(profile + "/role")).status_code == 404
        assert (await client.patch(profile, json={"name": "new"})).status_code == 404
        assert (await client.delete(profile)).status_code == 404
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

    retired = await client.post(f"{path}/{agent['id']}/retire")
    assert retired.status_code == 200
    assert retired.json() == {**agent, "status": "retired"}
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


async def test_worker_key_is_scoped_and_declarations_are_validated(
    client: AsyncClient,
    seeded_organization: OrganizationFixtureData,
    payload: dict[str, str],
) -> None:
    path = f"/v1/organizations/{seeded_organization.organization.id}/agents"
    created = (await client.post(path, json=payload)).json()
    agent_id = created["agent"]["id"]
    key = created["pairing_key"]
    capabilities = {
        "memory": {"version": 1},
        "another.package": {"version": 3, "options": {"labels": ["a", "b"]}},
    }
    declaration = {
        "harness": "mock",
        "llm": None,
        "client_version": "1.2.3",
        "capabilities": capabilities,
    }
    pair = "/pct/v1/pair"
    poll = "/pct/v1/poll"
    assert (await client.post(pair, json=declaration)).status_code == 403
    replacement = (await client.post(f"{path}/{agent_id}/regenerate-key")).json()
    old = {"Authorization": f"Bearer {key}"}
    assert (await client.post(pair, headers=old, json=declaration)).status_code == 401
    assert (await client.post(poll, headers=old)).status_code == 401
    worker = {"Authorization": f"Bearer {replacement['pairing_key']}"}
    for endpoint in ("setup", "gateway"):
        url = f"/pct/v1/{endpoint}"
        assert (await client.get(url)).status_code == 403
        assert (await client.get(url, headers=old)).status_code == 401
        assert (await client.get(url, headers=worker)).status_code == 409
    assert (await client.post(poll, headers=worker)).status_code == 409
    assert (await client.get(path, headers=worker)).status_code == 403

    for changes in (
        {"harness": "  "},
        {"client_version": ""},
        {"capabilities": {"memory": {"version": True}}},
        {"capabilities": {"memory": {"version": 1, "api_versions": "one"}}},
        {"capabilities": {"another.package": {"name": "unversioned"}}},
    ):
        invalid = await client.post(pair, headers=worker, json=declaration | changes)
        assert invalid.status_code == 422
    assert (await client.get(path)).json()[0]["status"] == "not_paired"

    paired = await client.post(pair, headers=worker, json=declaration)
    assert paired.status_code == 200
    agent = paired.json()
    assert agent["id"] == agent_id
    assert agent["status"] == "online"
    for field, value in declaration.items():
        assert agent[field] == value
    assert (await client.get("/pct/v1/setup", headers=worker)).json() == {
        **agent,
        "role": "",
        "skills": [],
        "secrets": [],
    }
    assert (await client.get("/pct/v1/gateway", headers=worker)).status_code == 204
    assert (await client.post(poll, headers=worker)).status_code == 204
    assert (await client.post(f"{path}/{agent_id}/regenerate-key")).status_code == 409
    redeclared = await client.post(
        pair,
        headers=worker,
        json=declaration | {"harness": "alternate", "capabilities": {}},
    )
    assert redeclared.status_code == 200
    assert redeclared.json()["paired_at"] == agent["paired_at"]
    assert redeclared.json()["capabilities"] == {}
    assert redeclared.json()["permissions"] == []
    managed = {**redeclared.json(), "permissions": ADMIN_PERMISSIONS}
    assert (await client.get(path)).json() == [managed]

    retired = await client.post(f"{path}/{agent_id}/retire")
    assert retired.json() == {**managed, "status": "retired"}
    assert (
        await client.post(pair, headers=worker, json=declaration)
    ).status_code == 401
    assert (await client.post(poll, headers=worker)).status_code == 401
    assert (await client.get(path)).json()[0]["status"] == "retired"


async def test_prisma_client_routes_refuse_agents_on_other_transports(
    client: AsyncClient,
    seeded_organization: OrganizationFixtureData,
    payload: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = f"/v1/organizations/{seeded_organization.organization.id}/agents"
    created = (await client.post(path, json=payload)).json()
    agent_id = UUID(created["agent"]["id"])
    worker = {"Authorization": f"Bearer {created['pairing_key']}"}
    pair = "/pct/v1/pair"
    assert (
        await client.post(pair, headers=worker, json=MOCK_DECLARATION)
    ).status_code == 200
    message = await agent_api.message_queue.enqueue(agent_id, "setup changed", {})
    secret = "local-test-gateway-signing-secret"
    monkeypatch.setattr(config, "AGENT_GATEWAY_SECRET", SecretStr(secret))
    key_hash = hmac.digest(
        config.AUTH_SECRET_KEY.encode(), created["pairing_key"].encode(), "sha256"
    ).hex()
    identity = await client.post(
        f"/pct/v1/gateway/identities/{agent_id}",
        params={"pairing": pairing_fingerprint(key_hash)},
        headers={"X-Agent-Gateway-Secret": secret},
    )
    assert identity.status_code == 204
    async with AsyncSession(seeded_organization.engine) as session, session.begin():
        await session.execute(
            update(AgentOrm).where(AgentOrm.id == agent_id).values(transport="sandbox")
        )

    requests = [
        client.post(pair, headers=worker, json=MOCK_DECLARATION),
        client.get("/pct/v1/setup", headers=worker),
        client.get("/pct/v1/gateway", headers=worker),
        client.post("/pct/v1/poll", headers=worker),
        client.post(
            f"/pct/v1/messages/{message.id}/confirm",
            headers=worker,
            json={"status": "done"},
        ),
    ]
    for request in requests:
        assert (await request).status_code == 403
    identity = await client.post(
        f"/pct/v1/gateway/identities/{agent_id}",
        params={"pairing": pairing_fingerprint(key_hash)},
        headers={"X-Agent-Gateway-Secret": secret},
    )
    assert identity.status_code == 404
    listed = (await client.get(f"{path}/{agent_id}")).json()
    assert listed["status"] == "offline"
    assert "transport" not in listed


async def test_profile_edits_are_limited_to_active_agents_and_reach_the_worker(
    client: AsyncClient,
    seeded_organization: OrganizationFixtureData,
    payload: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = f"/v1/organizations/{seeded_organization.organization.id}/agents"
    created = (await client.post(path, json=payload)).json()
    initial = created["agent"]
    profile = f"{path}/{initial['id']}"
    assert (await client.get(profile)).json() == initial
    assert (await client.patch(profile, json={"name": "new"})).status_code == 409
    assert (await client.post(profile + "/re-pair")).status_code == 409
    worker = {"Authorization": f"Bearer {created['pairing_key']}"}
    paired = (
        await client.post("/pct/v1/pair", headers=worker, json=MOCK_DECLARATION)
    ).json() | {"permissions": ADMIN_PERMISSIONS}
    assert (await client.get(profile)).json() == paired
    assert paired["last_seen_at"] == paired["paired_at"]
    for bad in (
        {"name": None},
        {"character": None},
        {"color": None},
        {"name": " "},
        {"character": "unknown"},
        {"color": "unknown"},
        {"bucket_secret_id": payload["bucket_secret_id"]},
        {"status": "retired"},
    ):
        assert (await client.patch(profile, json=bad)).status_code == 422
    with monkeypatch.context() as clock:
        clock.setattr("luml.infra.agent_transports.datetime", AfterMissedPolls)
        assert (await client.get(profile)).json() == {**paired, "status": "offline"}
        revised = await client.patch(profile, json={"name": " Renamed "})
        assert revised.json() == {**paired, "name": "Renamed", "status": "offline"}
    avatar = {"character": "codie", "color": "gold"}
    edited = (await client.patch(profile, json=avatar)).json()
    assert edited == {**paired, **avatar, "name": "Renamed"}
    [changed] = (await client.post("/pct/v1/poll", headers=worker)).json()
    assert (changed["type"], changed["content"]) == ("setup changed", {})
    assert (await client.get("/pct/v1/setup", headers=worker)).json()[
        "name"
    ] == "Renamed"


async def test_role_is_private_persistent_and_editable_only_while_active(
    client: AsyncClient,
    seeded_organization: OrganizationFixtureData,
    payload: dict[str, str],
    new_user: CreateUser,
) -> None:
    users = UserRepository(seeded_organization.engine)
    admin = await users.create_user(
        new_user.model_copy(update={"email": "role-admin@x.io"})
    )
    await users.create_organization_member(
        OrganizationMemberCreate(
            organization_id=seeded_organization.organization.id,
            user_id=admin.id,
            role=OrgRole.ADMIN,
        )
    )
    client.headers.update(_headers(admin))
    members = f"/v1/organizations/{seeded_organization.organization.id}/agents"
    created = (await client.post(members, json=payload)).json()
    profile = f"{members}/{created['agent']['id']}"
    role_path = f"{profile}/role"
    worker = {"Authorization": f"Bearer {created['pairing_key']}"}
    assert (await client.get(role_path)).json() == ""
    assert (await client.patch(profile, json={"role": "draft"})).status_code == 409
    paired = await client.post("/pct/v1/pair", headers=worker, json=MOCK_DECLARATION)
    assert paired.is_success
    assert (await client.get(role_path, headers=worker)).status_code == 403
    for invalid in [None, 42, "a\x00b", "é" * (512 * 1024 + 1)]:
        assert (await client.patch(profile, json={"role": invalid})).status_code == 422

    role = "  # Instructions\n\nKeep the team’s notes.\n"
    for value in (role, "", role):
        assert (await client.patch(profile, json={"role": value})).is_success
        assert (await client.get(role_path)).json() == value
        assert (await client.get("/pct/v1/setup", headers=worker)).json()[
            "role"
        ] == value
    assert "role" not in (await client.get(profile)).json()
    assert "role" not in (await client.get(members)).json()[0]
    [notice] = (await client.post("/pct/v1/poll", headers=worker)).json()
    assert (notice["type"], notice["content"]) == ("setup changed", {})

    moved = (await client.post(profile + "/re-pair")).json()
    assert (await client.get("/pct/v1/setup", headers=worker)).status_code == 401
    assert (await client.get(role_path)).json() == role
    assert (await client.patch(profile, json={"role": ""})).status_code == 409
    worker = {"Authorization": f"Bearer {moved['pairing_key']}"}
    assert (
        await client.post("/pct/v1/pair", headers=worker, json=MOCK_DECLARATION)
    ).is_success
    assert (await client.get("/pct/v1/setup", headers=worker)).json()["role"] == role
    assert (await client.post(profile + "/retire")).is_success
    assert (await client.get(role_path)).json() == role
    assert (await client.patch(profile, json={"role": ""})).status_code == 409


async def _assert_worker_key_revoked(
    client: AsyncClient, headers: dict[str, str], message_id: UUID
) -> None:
    for method, suffix, body in (
        ("POST", "pair", MOCK_DECLARATION),
        ("GET", "setup", None),
        ("GET", "gateway", None),
        ("POST", "poll", None),
        ("POST", f"messages/{message_id}/confirm", {"status": "done"}),
    ):
        refused = await client.request(
            method, f"/pct/v1/{suffix}", headers=headers, json=body
        )
        assert refused.status_code == 401


async def test_repair_keeps_profile_and_revokes_old_key_before_and_after_new_pairing(
    client: AsyncClient,
    seeded_organization: OrganizationFixtureData,
    payload: dict[str, str],
) -> None:
    path = f"/v1/organizations/{seeded_organization.organization.id}/agents"
    created = (await client.post(path, json=payload)).json()
    agent_id = UUID(created["agent"]["id"])
    profile = f"{path}/{agent_id}"
    old = {"Authorization": f"Bearer {created['pairing_key']}"}
    paired = (
        await client.post("/pct/v1/pair", headers=old, json=MOCK_DECLARATION)
    ).json()
    waiting = await agent_api.message_queue.enqueue(agent_id, "setup changed", {})
    responses = await asyncio.gather(
        client.post(profile + "/re-pair"), client.post(profile + "/re-pair")
    )
    assert sorted(result.status_code for result in responses) == [200, 409]
    rotated = next(result for result in responses if result.is_success)
    assert rotated.headers["Cache-Control"] == "no-store"
    fresh_key = rotated.json()["pairing_key"]
    assert fresh_key != created["pairing_key"]
    new = {"Authorization": f"Bearer {fresh_key}"}
    expected = {
        **paired,
        "status": "not_paired",
        "paired_at": None,
        "permissions": ADMIN_PERMISSIONS,
    }
    assert rotated.json()["agent"] == expected
    assert (await client.get(profile)).json() == expected
    assert (await client.get("/pct/v1/setup", headers=new)).status_code == 409
    await _assert_worker_key_revoked(client, old, waiting.id)

    response = await client.post(
        "/pct/v1/pair", headers=new, json=MOCK_DECLARATION | {"harness": "second"}
    )
    assert response.json()["id"] == str(agent_id)
    assert response.json()["harness"] == "second"
    assert (await client.post("/pct/v1/poll", headers=new)).json() == [
        waiting.model_dump(mode="json")
    ]
    await _assert_worker_key_revoked(client, old, waiting.id)


@pytest.mark.parametrize("state", ["active", "not_paired", "retired"])
async def test_delete_is_permanent_for_every_state_and_cleans_queue(
    state: str,
    client: AsyncClient,
    seeded_organization: OrganizationFixtureData,
    payload: dict[str, str],
    probe_package: asyncio.Queue[MessageOutcome],
) -> None:
    path = f"/v1/organizations/{seeded_organization.organization.id}/agents"
    created = (await client.post(path, json=payload)).json()
    agent_id = UUID(created["agent"]["id"])
    profile = f"{path}/{agent_id}"
    worker = {"Authorization": f"Bearer {created['pairing_key']}"}
    if state != "not_paired":
        assert (
            await client.post("/pct/v1/pair", headers=worker, json=MOCK_DECLARATION)
        ).is_success
    pending = await agent_api.message_queue.enqueue(agent_id, "probe", {})
    if state == "retired":
        retired = (await client.post(profile + "/retire")).json()
        assert (retired["status"], retired["harness"]) == ("retired", "mock")
        assert (await client.get(profile)).json() == retired
        assert (await client.patch(profile, json={"name": "later"})).status_code == 409
        for suffix in ("retire", "re-pair", "regenerate-key"):
            assert (await client.post(f"{profile}/{suffix}")).status_code == 409
        assert (await client.get("/pct/v1/setup", headers=worker)).status_code == 401
        async with AsyncSession(seeded_organization.engine) as session:
            assert await session.get(AgentMessageOrm, pending.id) is None

    removed = await client.delete(profile)
    assert (removed.status_code, removed.content) == (204, b"")
    assert (await client.get(profile)).status_code == 404
    assert (await client.delete(profile)).status_code == 404
    assert (await client.get(path)).json() == []
    async with another_instance() as other:
        assert (await other.post("/pct/v1/poll", headers=worker)).status_code == 401
    await agent_api.message_queue.maintain()
    outcome = probe_package.get_nowait()
    assert (outcome.id, outcome.status) == (pending.id, "not delivered")
    replacement = await client.post(path, json=payload)
    assert replacement.status_code == 201


@asynccontextmanager
async def live_server(config: uvicorn.Config) -> AsyncGenerator[str]:
    app_socket = socket.socket()
    app_socket.bind(("127.0.0.1", 0))
    app_socket.listen()
    platform = f"http://127.0.0.1:{app_socket.getsockname()[1]}"
    server = uvicorn.Server(config)
    serving = asyncio.create_task(server.serve(sockets=[app_socket]))
    try:
        yield platform
    finally:
        server.should_exit = True
        await serving
        # Asked to exit during startup, uvicorn returns without closing its listener;
        # its stale selector entry then stalls a later connection that reuses the fd.
        for listener in server.servers:
            listener.close()
        app_socket.close()


@pytest.fixture
async def live_platform(app: AppService) -> AsyncIterator[tuple[str, asyncio.Event]]:
    polled = asyncio.Event()

    @app.middleware("http")
    async def observe_poll(
        request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        response = await call_next(request)
        if request.url.path == "/pct/v1/poll" and response.status_code == 204:
            polled.set()
        return response

    async with live_server(uvicorn.Config(app, lifespan="off", log_config=None)) as url:
        yield url, polled


async def test_a_live_server_stopped_at_once_stalls_no_later_connection() -> None:
    answering = FastAPI()

    @answering.get("/")
    async def root() -> dict[str, str]:
        return {}

    def served() -> uvicorn.Config:
        return uvicorn.Config(answering, lifespan="off", log_config=None)

    async with live_server(served()):
        pass
    async with live_server(served()) as url, asyncio.timeout(10):
        for _ in range(3):
            async with AsyncClient(base_url=url, timeout=2, trust_env=False) as fresh:
                assert (await fresh.get("/")).is_success


class AfterMissedPolls:
    @staticmethod
    def now(tz: tzinfo | None = None) -> datetime:
        return datetime.now(tz) + ONLINE_WINDOW + timedelta(minutes=1)


async def test_live_prisma_client_pairs_polls_goes_offline_and_restarts(
    live_platform: tuple[str, asyncio.Event],
    seeded_organization: OrganizationFixtureData,
    payload: dict[str, str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    platform, polled = live_platform
    data = seeded_organization
    path = f"/v1/organizations/{data.organization.id}/agents"
    prisma_src = Path(__file__).resolve().parents[4] / "prisma" / "src"
    env = {**os.environ, "PYTHONPATH": str(prisma_src)}
    capabilities = '{"extension": {"version": 2, "tools": ["mock"]}}'
    async with AsyncClient(base_url=platform, headers=_headers(data.user)) as admin:
        created = await admin.post(path, json=payload)
        assert created.status_code == 201
        agent = created.json()["agent"]
        assert agent["status"] == "not_paired"
        env["LUML_PRISMA_PAIRING_KEY"] = created.json()["pairing_key"]
        for harness_name in ("mock", "restarted mock"):
            polled.clear()
            process = await asyncio.create_subprocess_exec(
                sys.executable,
                "-m",
                "luml_prisma.client",
                "--data-dir",
                str(tmp_path),
                "--harness-name",
                harness_name,
                "--capabilities",
                capabilities,
                *(
                    ["--platform-url", platform]
                    if "LUML_PRISMA_PAIRING_KEY" in env
                    else []
                ),
                env=env,
                stdin=asyncio.subprocess.DEVNULL,
            )
            try:
                await asyncio.wait_for(polled.wait(), timeout=10)
                [online] = (await admin.get(path)).json()
                assert online["id"] == agent["id"]
                assert online["status"] == "online"
                assert online["harness"] == harness_name
                assert online["llm"] is None
                assert online["client_version"]
                assert online["capabilities"] == {
                    "extension": {"version": 2, "tools": ["mock"]}
                }
                assert (tmp_path / "memory").is_dir()
            finally:
                if process.returncode is None:
                    process.terminate()
                await process.wait()
            env.pop("LUML_PRISMA_PAIRING_KEY", None)

            with monkeypatch.context() as clock:
                clock.setattr("luml.infra.agent_transports.datetime", AfterMissedPolls)
                [offline] = (await admin.get(path)).json()
                assert offline == {**online, "status": "offline"}


@pytest.fixture
def probe_package(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> asyncio.Queue[MessageOutcome]:
    outcomes: asyncio.Queue[MessageOutcome] = asyncio.Queue()
    definition = MessageType("probe", timedelta(hours=1), False, outcomes.put)
    types = {
        **agent_messages.registered_message_types(),
        "probe": definition,
        "unknown probe": definition,
        "read role": definition,
        "create artifact": definition,
        "hold work": definition,
    }
    monkeypatch.setattr(agent_messages, "registered_message_types", lambda: types)

    metadata = tmp_path / "probe-1.0.dist-info"
    metadata.mkdir()
    (metadata / "METADATA").write_text("Name: probe\nVersion: 1.0\n")
    (metadata / "entry_points.txt").write_text(
        "[luml_prisma.message_handlers]\n"
        "probe = probe:handle\nread role = probe:read_role\n"
        "create artifact = probe:create_artifact\n"
        "hold work = probe:hold_work\n"
    )
    return outcomes


async def test_platform_reports_expiry_without_an_agent_poll(
    app: AppService,
    client: AsyncClient,
    seeded_organization: OrganizationFixtureData,
    payload: dict[str, str],
    probe_package: asyncio.Queue[MessageOutcome],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    members = f"/v1/organizations/{seeded_organization.organization.id}/agents"
    created = await client.post(members, json=payload)
    agent_id = UUID(created.json()["agent"]["id"])
    sent = await agent_api.message_queue.enqueue(agent_id, "probe", {})
    async with AsyncSession(seeded_organization.engine) as session, session.begin():
        await session.execute(
            update(AgentMessageOrm)
            .where(AgentMessageOrm.id == sent.id)
            .values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
        )
    monkeypatch.setattr(agent_api, "MAINTENANCE_INTERVAL_SECONDS", 0.01)
    async with app.router.lifespan_context(app):
        outcome = await asyncio.wait_for(probe_package.get(), timeout=5)
        assert (outcome.id, outcome.status) == (sent.id, "not delivered")


@asynccontextmanager
async def live_gateway(
    platform: str, monkeypatch: pytest.MonkeyPatch
) -> AsyncGenerator[AsyncExitStack]:
    root = Path(__file__).resolve().parents[4]
    monkeypatch.syspath_prepend(str(root / "gateway"))
    secret = "local-test-gateway-signing-secret"
    monkeypatch.setenv("AGENT_GATEWAY_SECRET", secret)
    monkeypatch.setattr(config, "API_URL", platform)
    monkeypatch.setattr(config, "AGENT_GATEWAY_SECRET", SecretStr(secret))
    gateway = uvicorn.Config(
        "luml_agent_gateway.app:create_app",
        factory=True,
        lifespan="off",
        log_config=None,
    )
    async with AsyncExitStack() as servers:
        url = await servers.enter_async_context(live_server(gateway))
        monkeypatch.setattr(config, "AGENT_GATEWAY_URL", url)
        yield servers


@pytest.mark.parametrize(
    "delete_owner_account", [False, True], ids=["organization", "account"]
)
async def test_deleting_organization_revokes_gateway_access(
    delete_owner_account: bool,
    live_platform: tuple[str, asyncio.Event],
    client: AsyncClient,
    seeded_organization: OrganizationFixtureData,
    payload: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    organization = f"/v1/organizations/{seeded_organization.organization.id}"
    created = (await client.post(f"{organization}/agents", json=payload)).json()
    worker = {"Authorization": f"Bearer {created['pairing_key']}"}
    declaration = {
        "harness": "mock",
        "llm": None,
        "client_version": "1",
        "capabilities": {},
    }
    assert (
        await client.post("/pct/v1/pair", json=declaration, headers=worker)
    ).is_success
    async with live_gateway(live_platform[0], monkeypatch):
        identity = f"/pct/v1/gateway/identities/{created['agent']['id']}"
        assert (await client.post(identity, headers=worker)).status_code == 401
        grant = (await client.get("/pct/v1/gateway", headers=worker)).json()
        headers = {"Authorization": f"Bearer {grant['token']}"}
        async with connect(
            grant["url"], additional_headers=headers, proxy=None
        ) as socket:
            path = "/v1/auth/users/me" if delete_owner_account else organization
            assert (await client.delete(path)).is_success
            with pytest.raises(ConnectionClosed):
                await asyncio.wait_for(socket.recv(), 2)
        with pytest.raises(InvalidStatus) as refused:
            await connect(grant["url"], additional_headers=headers, proxy=None)
        assert refused.value.response.status_code == 403


@pytest.mark.parametrize("operation", ["re-pair", "retire", "delete"])
async def test_profile_management_revokes_gateway_socket_and_grant(
    operation: str,
    live_platform: tuple[str, asyncio.Event],
    client: AsyncClient,
    seeded_organization: OrganizationFixtureData,
    payload: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = f"/v1/organizations/{seeded_organization.organization.id}/agents"
    created = (await client.post(path, json=payload)).json()
    profile = f"{path}/{created['agent']['id']}"
    worker = {"Authorization": f"Bearer {created['pairing_key']}"}
    pair = "/pct/v1/pair"
    clock = Mock(wraps=datetime)
    clock.now.return_value = datetime(2026, 1, 1, tzinfo=UTC)
    monkeypatch.setattr("luml.repositories.agents.datetime", clock)
    first = await client.post(pair, headers=worker, json=MOCK_DECLARATION)
    assert first.is_success
    async with live_gateway(live_platform[0], monkeypatch):
        grant = (await client.get("/pct/v1/gateway", headers=worker)).json()
        headers = {"Authorization": f"Bearer {grant['token']}"}

        async def assert_old_grant_refused() -> None:
            with pytest.raises(InvalidStatus) as refused:
                await connect(grant["url"], additional_headers=headers, proxy=None)
            assert refused.value.response.status_code == 403

        async with connect(
            grant["url"], additional_headers=headers, proxy=None
        ) as socket:
            if operation == "delete":
                result = await client.delete(profile)
                assert result.status_code == 204
            else:
                result = await client.post(f"{profile}/{operation}")
                assert result.is_success
            with pytest.raises(ConnectionClosed):
                await asyncio.wait_for(socket.recv(), timeout=2)
        await assert_old_grant_refused()

        if operation == "re-pair":
            new = {"Authorization": f"Bearer {result.json()['pairing_key']}"}
            second = await client.post(pair, headers=new, json=MOCK_DECLARATION)
            assert second.is_success
            assert second.json()["paired_at"] == first.json()["paired_at"]
            fresh = (await client.get("/pct/v1/gateway", headers=new)).json()
            fresh_headers = {"Authorization": f"Bearer {fresh['token']}"}
            async with connect(
                fresh["url"], additional_headers=fresh_headers, proxy=None
            ) as replacement:
                pong = await replacement.ping()
                await asyncio.wait_for(pong, timeout=2)
                await assert_old_grant_refused()


async def test_replacement_receives_wakes_across_a_delayed_disconnect(
    live_platform: tuple[str, asyncio.Event],
    client: AsyncClient,
    seeded_organization: OrganizationFixtureData,
    payload: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    members = f"/v1/organizations/{seeded_organization.organization.id}/agents"
    created = (await client.post(members, json=payload)).json()
    agent_id = UUID(created["agent"]["id"])
    profile = f"{members}/{agent_id}"

    async def pair_and_connect(
        key: str, *, replacing: bool = False
    ) -> ClientConnection:
        worker = {"Authorization": f"Bearer {key}"}
        paired = await client.post(
            "/pct/v1/pair", headers=worker, json=MOCK_DECLARATION
        )
        assert paired.is_success
        if replacing:
            with monkeypatch.context() as clock:
                clock.setattr("luml.infra.agent_transports.datetime", AfterMissedPolls)
                assert (await client.get(members)).json()[0]["status"] == "offline"
        grant = (await client.get("/pct/v1/gateway", headers=worker)).json()
        headers = {"Authorization": f"Bearer {grant['token']}"}
        return await connect(grant["url"], additional_headers=headers, proxy=None)

    async with live_gateway(live_platform[0], monkeypatch) as sockets:
        old = await pair_and_connect(created["pairing_key"])
        sockets.push_async_callback(old.close)
        delayed = AsyncMock(side_effect=ReadTimeout("Disconnect timed out"))
        with monkeypatch.context() as timeout:
            timeout.setattr(AsyncHTTPTransport, "handle_async_request", delayed)
            moved = await client.post(f"{profile}/re-pair")
        assert moved.is_success
        await agent_api.message_queue.enqueue(agent_id, "setup changed", {})
        replacement = await pair_and_connect(
            moved.json()["pairing_key"], replacing=True
        )
        sockets.push_async_callback(replacement.close)
        with monkeypatch.context() as clock:
            clock.setattr("luml.infra.agent_transports.datetime", AfterMissedPolls)
            agent = (await client.get(members)).json()[0]
            assert agent["status"] == "online"
            assert "gateway_pairing" not in agent
        assert (await client.patch(profile, json={"name": "Moved"})).is_success
        assert await asyncio.wait_for(replacement.recv(), timeout=2) == "wake"

        assert delayed.await_args is not None
        async with AsyncClient(trust_env=False) as sender:
            assert (await sender.send(delayed.await_args.args[0])).is_success
        with pytest.raises(ConnectionClosed):
            await asyncio.wait_for(old.recv(), timeout=2)
        await agent_api.message_queue.enqueue(agent_id, "setup changed", {})
        assert await asyncio.wait_for(replacement.recv(), timeout=2) == "wake"


@asynccontextmanager
async def live_mock_agent(
    platform: str,
    data_dir: Path,
    pairing_key: str,
    interval: str,
    *,
    release_dir: Path | None = None,
) -> AsyncGenerator[None]:
    root = Path(__file__).resolve().parents[4]
    env = {
        "PYTHONPATH": os.pathsep.join(
            map(str, [root / "prisma/src", root / "prisma/tests", data_dir])
        ),
        "LUML_PRISMA_PAIRING_KEY": pairing_key,
    }
    if release_dir is not None:
        env.update(
            PATH=os.environ["PATH"],
            UV_FIND_LINKS=str(release_dir),
            UV_NO_INDEX="1",
            UV_OFFLINE="1",
            UV_NO_CACHE="1",
        )
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        "luml_prisma.client",
        "--data-dir",
        str(data_dir),
        "--platform-url",
        platform,
        "--poll-interval",
        interval,
        cwd=data_dir if release_dir else None,
        env=env,
        stdin=asyncio.subprocess.DEVNULL,
    )
    try:
        yield
    finally:
        if process.returncode is None:
            process.terminate()
        await process.wait()


@pytest.mark.parametrize("gateway_running", [True, False], ids=["wake", "poll"])
async def test_package_message_reaches_live_client_and_is_confirmed(
    gateway_running: bool,
    live_platform: tuple[str, asyncio.Event],
    client: AsyncClient,
    seeded_organization: OrganizationFixtureData,
    payload: dict[str, str],
    probe_package: asyncio.Queue[MessageOutcome],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    platform, polled = live_platform
    members = f"/v1/organizations/{seeded_organization.organization.id}/agents"
    created = await client.post(members, json=payload)
    assert created.status_code == 201
    agent_id = UUID(created.json()["agent"]["id"])

    async with (
        live_gateway(platform, monkeypatch) as servers,
        live_mock_agent(
            platform,
            tmp_path,
            created.json()["pairing_key"],
            "3600" if gateway_running else "0.2",
        ),
        asyncio.timeout(15),
    ):
        await polled.wait()
        # Move past the last-contact window to observe actual socket presence.
        with monkeypatch.context() as clock:
            clock.setattr("luml.infra.agent_transports.datetime", AfterMissedPolls)
            while (await client.get(members)).json()[0]["status"] != "online":
                await asyncio.sleep(0.02)

        if not gateway_running:
            await servers.aclose()

        for text in (" joined", " received a message"):
            sent = await agent_api.message_queue.enqueue(
                agent_id, "probe", {"text": text}, key="thread"
            )
            outcome = await probe_package.get()
            assert (outcome.id, outcome.status, outcome.reason) == (
                sent.id,
                "done",
                None,
            )
            receipt = tmp_path / "memory" / str(sent.id)
            assert receipt.read_text() == payload["name"] + text
        unknown = await agent_api.message_queue.enqueue(agent_id, "unknown probe", {})
        unsupported = await probe_package.get()
        assert (unsupported.id, unsupported.status) == (
            unknown.id,
            "not supported",
        )


def build_release_wheel(tmp_path: Path, version: str, release_state: str) -> Path:
    # Written directly so that no build backend has to be cached or downloaded.
    source = Path(__file__).resolve().parents[4] / "prisma/src/luml_prisma"
    files = {
        f"luml_prisma/{path.relative_to(source)}": path.read_bytes()
        for path in sorted(source.rglob("*"))
        if path.is_file() and "__pycache__" not in path.parts
    }
    files["luml_prisma/version.py"] = f'__version__ = "{version}"\n'.encode()
    if release_state == "broken-import":
        files["luml_prisma/client.py"] = b'raise ImportError("Invalid test release")\n'
    elif release_state == "broken-start":
        files["luml_prisma/client.py"] = (
            b"import argparse\n\n"
            b"def main() -> None:\n"
            b"    argparse.ArgumentParser().parse_known_args()\n"
            b'    raise RuntimeError("The test release could not start: '
            b'pair_sensitive")\n'
        )
    elif release_state == "early-return":
        files["luml_prisma/client.py"] = b"def main() -> None:\n    return\n"
    dist_info = f"luml_prisma-{version}.dist-info"
    files[f"{dist_info}/METADATA"] = (
        f"Metadata-Version: 2.1\nName: luml-prisma\nVersion: {version}\n".encode()
    )
    files[f"{dist_info}/WHEEL"] = (
        b"Wheel-Version: 1.0\nGenerator: luml-tests\n"
        b"Root-Is-Purelib: true\nTag: py3-none-any\n"
    )
    files[f"{dist_info}/entry_points.txt"] = (
        b"[console_scripts]\nluml-prisma = luml_prisma.client:main\n"
    )
    record = [
        f"{name},sha256="
        f"{urlsafe_b64encode(hashlib.sha256(data).digest()).decode().rstrip('=')},"
        f"{len(data)}\n"
        for name, data in files.items()
    ]
    files[f"{dist_info}/RECORD"] = "".join(
        [*record, f"{dist_info}/RECORD,,\n"]
    ).encode()
    wheels = tmp_path / "wheels"
    wheels.mkdir(exist_ok=True)
    with ZipFile(wheels / f"luml_prisma-{version}-py3-none-any.whl", "w") as wheel:
        for name, data in files.items():
            wheel.writestr(name, data)
    # The project from which Prisma runs does not configure the client's installer.
    (tmp_path / "uv.toml").write_text('required-version = "<0.0.1"\n')
    return wheels


@pytest.fixture
def release_wheels(
    release_state: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Path:
    monkeypatch.setattr(config, "PRISMA_CLIENT_VERSION", "1.7.1.0")
    return build_release_wheel(tmp_path, "1.7.1", release_state)


@pytest.mark.parametrize(
    "release_state", ["working", "broken-import", "broken-start", "early-return"]
)
async def test_live_client_update(
    release_state: str,
    release_wheels: Path,
    live_platform: tuple[str, asyncio.Event],
    client: AsyncClient,
    seeded_organization: OrganizationFixtureData,
    payload: dict[str, str],
    probe_package: asyncio.Queue[MessageOutcome],
    tmp_path: Path,
) -> None:
    target = config.PRISMA_CLIENT_VERSION
    platform, polled = live_platform
    members = f"/v1/organizations/{seeded_organization.organization.id}/agents"
    created = (await client.post(members, json=payload)).json()
    agent_id = UUID(created["agent"]["id"])
    profile = f"{members}/{agent_id}"
    memory = tmp_path / "memory"
    async with (
        live_mock_agent(
            platform,
            tmp_path,
            created["pairing_key"],
            "0.05",
            release_dir=release_wheels,
        ),
        asyncio.timeout(30),
    ):
        await polled.wait()
        original = (await client.get(profile)).json()
        available = {"status": "available", "version": target, "reason": None}
        assert original["client_update"] == available
        initial_version = original["client_version"]
        work = await agent_api.message_queue.enqueue(agent_id, "hold work", {})
        while not (memory / "started").exists():
            await asyncio.sleep(0.02)
        requested = await client.post(
            f"{profile}/update-client", json={"version": target}
        )
        assert requested.status_code == 200
        updating = {**available, "status": "updating"}
        assert requested.json()["client_update"] == updating
        busy = (await client.get(profile)).json()
        while busy["last_seen_at"] == requested.json()["last_seen_at"]:
            await asyncio.sleep(0.02)
            busy = (await client.get(profile)).json()
        assert (busy["client_update"], busy["client_version"]) == (
            updating,
            initial_version,
        )
        (memory / "release").touch()
        finished = await probe_package.get()
        assert (finished.id, finished.status) == (work.id, "done")
        assert (memory / str(work.id)).read_text() == initial_version

        while True:
            result = (await client.get(profile)).json()
            if result["client_update"] != updating:
                break
            await asyncio.sleep(0.02)
        if release_state != "working":
            assert result["client_update"]["status"] == "failed"
            cause = {
                "broken-import": "Invalid test release",
                "broken-start": "The test release could not start",
                "early-return": "before its first successful poll",
            }[release_state]
            assert cause in result["client_update"]["reason"]
            assert "pair_sensitive" not in result["client_update"]["reason"]
            expected_version = initial_version
        else:
            assert result["client_update"] is None
            expected_version = "1.7.1"
        assert result["client_version"] == expected_version
        probe = await agent_api.message_queue.enqueue(agent_id, "hold work", {})
        receipt = await probe_package.get()
        assert (receipt.id, receipt.status) == (probe.id, "done")
        assert (memory / str(probe.id)).read_text() == expected_version

    polled.clear()
    async with live_mock_agent(
        platform, tmp_path, "", "0.05", release_dir=release_wheels
    ):
        await asyncio.wait_for(polled.wait(), timeout=10)
        restarted = (await client.get(profile)).json()
        assert (restarted["id"], restarted["client_version"]) == (
            original["id"],
            expected_version,
        )
    async with AsyncSession(seeded_organization.engine) as session:
        confirmation = await session.scalar(
            select(AgentMessageOrm.status).where(
                AgentMessageOrm.agent_id == agent_id, AgentMessageOrm.type == "update"
            )
        )
        assert confirmation == ("done" if release_state == "working" else "failed")


async def test_damaged_active_release_falls_back_and_can_be_reinstalled(
    live_platform: tuple[str, asyncio.Event],
    client: AsyncClient,
    seeded_organization: OrganizationFixtureData,
    payload: dict[str, str],
    probe_package: asyncio.Queue[MessageOutcome],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    platform, polled = live_platform
    members = f"/v1/organizations/{seeded_organization.organization.id}/agents"
    created = (await client.post(members, json=payload)).json()
    agent_id = UUID(created["agent"]["id"])
    profile = f"{members}/{agent_id}"
    versions = ["2.0", "2.1", "2.2"]
    for version in versions:
        build_release_wheel(tmp_path, version, "working")
    wheels = tmp_path / "wheels"
    releases = tmp_path / "releases"

    async def install(version: str) -> None:
        monkeypatch.setattr(config, "PRISMA_CLIENT_VERSION", version)
        response = await client.post(
            f"{profile}/update-client", json={"version": version}
        )
        assert response.status_code == 200
        while (await client.get(profile)).json()["client_version"] != version:
            await asyncio.sleep(0.02)
        message = await agent_api.message_queue.enqueue(
            agent_id, "hold work", {}, key="client"
        )
        receipt = await probe_package.get()
        assert (receipt.id, receipt.status) == (message.id, "done")
        assert (tmp_path / "memory" / str(message.id)).read_text() == version

    async with (
        asyncio.timeout(30),
        live_mock_agent(
            platform, tmp_path, created["pairing_key"], "0.05", release_dir=wheels
        ),
    ):
        await polled.wait()
        (tmp_path / "memory/release").touch()
        for version in versions:
            await install(version)
        assert not (releases / versions[0]).exists()

    (releases / "2.2/luml_prisma/client.py").unlink()
    polled.clear()
    async with (
        asyncio.timeout(30),
        live_mock_agent(platform, tmp_path, "", "0.05", release_dir=wheels),
    ):
        await polled.wait()
        while (await client.get(profile)).json()["client_version"] != "2.1":
            await asyncio.sleep(0.02)
        await install("2.2")


async def test_role_reaches_harness_by_poll_and_after_offline_notification_expires(
    live_platform: tuple[str, asyncio.Event],
    client: AsyncClient,
    seeded_organization: OrganizationFixtureData,
    payload: dict[str, str],
    probe_package: asyncio.Queue[MessageOutcome],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    platform, polled = live_platform
    members = f"/v1/organizations/{seeded_organization.organization.id}/agents"
    created = (await client.post(members, json=payload)).json()
    agent_id = UUID(created["agent"]["id"])
    profile = f"{members}/{agent_id}"
    key = created["pairing_key"]
    ready: asyncio.Queue[MessageOutcome] = asyncio.Queue()
    types = dict(agent_messages.registered_message_types())
    types["setup changed"] = replace(types["setup changed"], on_outcome=ready.put)
    monkeypatch.setattr(agent_messages, "registered_message_types", lambda: types)

    async def role_in_harness() -> str:
        probe = await agent_api.message_queue.enqueue(agent_id, "read role", {})
        result = await probe_package.get()
        assert (result.id, result.status) == (probe.id, "done")
        return (tmp_path / "memory" / str(probe.id)).read_text(encoding="utf-8")

    async with live_gateway(platform, monkeypatch) as gateway, asyncio.timeout(20):
        await gateway.aclose()
        async with live_mock_agent(platform, tmp_path, key, "0.1"):
            await polled.wait()
            assert (
                await client.patch(profile, json={"role": "Written in the editor"})
            ).is_success
            assert (await ready.get()).status == "done"
            assert await role_in_harness() == "Written in the editor"

        offline_role = "# Imported instructions\n\nKeep the team’s notes.\n"
        assert (await client.patch(profile, json={"role": offline_role})).is_success
        async with AsyncSession(seeded_organization.engine) as session, session.begin():
            await session.execute(
                update(AgentMessageOrm)
                .where(
                    AgentMessageOrm.agent_id == agent_id,
                    AgentMessageOrm.confirmed_at.is_(None),
                )
                .values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
            )
        await agent_api.message_queue.maintain()
        assert (await ready.get()).status == "not delivered"
        polled.clear()
        async with live_mock_agent(platform, tmp_path, key, "0.1"):
            await polled.wait()
            assert await role_in_harness() == offline_role


@pytest.fixture
def package_work(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> AgentWorkRepository:
    # The live API and the test package share the function-scoped migrated database.
    monkeypatch.setattr(
        RepositoryBase, "_get_session", lambda self: AsyncSession(engine)
    )
    return AgentWorkRepository(engine)


@pytest.fixture
async def orbit_agent(
    client: AsyncClient,
    seeded_orbit: OrbitFixtureData,
    payload: dict[str, str],
    package_work: AgentWorkRepository,
) -> tuple[UUID, dict[str, str]]:
    data = seeded_orbit
    members = f"/v1/organizations/{data.organization.id}/agents"
    created = (await client.post(members, json=payload)).json()
    agent_id = UUID(created["agent"]["id"])
    worker = {"Authorization": f"Bearer {created['pairing_key']}"}
    assert (
        await client.post("/pct/v1/pair", headers=worker, json=MOCK_DECLARATION)
    ).status_code == 200
    await OrbitRepository(data.engine).set_agent_membership(
        data.organization.id, data.orbit.id, agent_id, assigned=True
    )
    return agent_id, worker


async def _work_token(
    client: AsyncClient, worker: dict[str, str], work_id: UUID
) -> dict[str, str]:
    fetched = await client.post(f"/agents/v1/work/{work_id}/token", headers=worker)
    assert fetched.status_code == 200, fetched.text
    return {"Authorization": f"Bearer {fetched.json()['token']}"}


async def test_client_routes_left_the_agents_prefix_but_work_tokens_stayed(
    client: AsyncClient,
    seeded_orbit: OrbitFixtureData,
    orbit_agent: tuple[UUID, dict[str, str]],
    package_work: AgentWorkRepository,
) -> None:
    agent_id, worker = orbit_agent
    old_pair = await client.post(
        "/agents/v1/pair", headers=worker, json=MOCK_DECLARATION
    )
    assert old_pair.status_code == 404
    assert (await client.post("/agents/v1/poll", headers=worker)).status_code == 404
    assert (await client.post("/pct/v1/poll", headers=worker)).status_code == 204
    work = await package_work.open(
        agent_id=agent_id,
        orbit_id=seeded_orbit.orbit.id,
        responsible_user_id=seeded_orbit.user.id,
    )
    await _work_token(client, worker, work)
    moved = await client.post(f"/pct/v1/work/{work}/token", headers=worker)
    assert moved.status_code == 404


async def test_live_package_work_creates_artifact_and_keeps_author_after_deletion(
    package_work: AgentWorkRepository,
    live_platform: tuple[str, asyncio.Event],
    seeded_collection: CollectionFixtureData,
    client: AsyncClient,
    payload: dict[str, str],
    tmp_path: Path,
    probe_package: asyncio.Queue[MessageOutcome],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    data = seeded_collection
    org = f"/v1/organizations/{data.organization.id}"
    orbit = f"{org}/orbits/{data.orbit.id}"
    created = (await client.post(f"{org}/agents", json=payload)).json()
    agent_id = UUID(created["agent"]["id"])
    bucket = FastAPI()
    stored = tmp_path / "result.luml"

    @bucket.put("/result.luml", status_code=204)
    async def upload_object(request: Request) -> None:
        assert "Authorization" not in request.headers
        assert request.headers["If-None-Match"] == "*"
        stored.write_bytes(await request.body())

    platform, polled = live_platform
    monkeypatch.setattr(config, "API_URL", platform)
    async with (
        live_server(uvicorn.Config(bucket, lifespan="off", log_config=None)) as storage,
        live_mock_agent(platform, tmp_path, created["pairing_key"], "0.1"),
        asyncio.timeout(15),
    ):
        upload = S3UploadDetails(
            url=f"{storage}/result.luml",
            headers={"If-None-Match": "*"},
            bucket_location="result.luml",
            bucket_secret_id=data.bucket_secret.id,
        )
        monkeypatch.setattr(
            ArtifactHandler,
            "_get_storage_client",
            AsyncMock(
                return_value=AsyncMock(create_upload=AsyncMock(return_value=upload))
            ),
        )
        await polled.wait()
        assert (await client.put(f"{orbit}/agents/{agent_id}")).status_code == 204
        await OrbitRepository(data.engine).create_orbit_member(
            OrbitMemberCreate(
                user_id=data.user.id, orbit_id=data.orbit.id, role=OrbitRole.MEMBER
            )
        )
        work_id = await package_work.open(
            agent_id=agent_id, orbit_id=data.orbit.id, responsible_user_id=data.user.id
        )
        sent = await agent_api.message_queue.enqueue(
            agent_id,
            "create artifact",
            {"work_id": str(work_id), "collection_id": str(data.collection.id)},
        )
        result = await probe_package.get()
        assert (result.id, result.status, result.reason) == (sent.id, "done", None)
        artifact_id = UUID((tmp_path / "memory" / str(sent.id)).read_text())

    path = f"{orbit}/collections/{data.collection.id}/artifacts/{artifact_id}"
    artifact = (await client.get(path)).json()
    assert artifact["created_by_user"] == payload["name"]
    assert artifact["status"] == "uploaded"
    assert artifact["file_hash"] == hashlib.sha256(stored.read_bytes()).hexdigest()
    assert (await client.delete(f"{org}/agents/{agent_id}")).status_code == 204
    assert (await client.get(path)).json()["created_by_user"] == payload["name"]


async def test_agent_work_requires_both_current_memberships_and_the_addressed_orbit(
    client: AsyncClient,
    seeded_orbit: OrbitFixtureData,
    orbit_agent: tuple[UUID, dict[str, str]],
    package_work: AgentWorkRepository,
) -> None:
    data = seeded_orbit
    agent_id, worker = orbit_agent
    org = f"/v1/organizations/{data.organization.id}"
    path = f"{org}/orbits/{data.orbit.id}"
    repo = OrbitRepository(data.engine)
    work = await package_work.open(
        agent_id=agent_id, orbit_id=data.orbit.id, responsible_user_id=data.user.id
    )
    headers = await _work_token(client, worker, work)
    # Even the responsible organization owner must belong to this orbit.
    assert (await client.get(path, headers=headers)).status_code == 403
    member = await repo.create_orbit_member(
        OrbitMemberCreate(
            user_id=data.user.id, orbit_id=data.orbit.id, role=OrbitRole.ADMIN
        )
    )
    response = await client.get(path, headers=headers)
    assert response.status_code == 200
    assert response.json()["permissions"]["artifact"] == [
        "list",
        "read",
        "create",
        "update",
    ]
    assert (await client.delete(path, headers=headers)).status_code == 403
    for target in (
        f"{org}/agents",
        f"{org}/orbits/{uuid7()}",
        path.replace(str(data.organization.id), str(uuid7())),
        "/v1/auth/users/me",
    ):
        assert (await client.get(target, headers=headers)).status_code == 403
    assert (await client.get(path, headers=worker)).status_code == 403
    made_up = {"Authorization": "Bearer work_made-up"}
    assert (await client.get(path, headers=made_up)).status_code == 401
    await repo.delete_orbit_member(member.id, data.orbit.id)
    assert (await client.get(path, headers=headers)).status_code == 403
    await repo.create_orbit_member(
        OrbitMemberCreate(
            user_id=data.user.id, orbit_id=data.orbit.id, role=OrbitRole.MEMBER
        )
    )
    async with AsyncSession(data.engine) as session, session.begin():
        await session.execute(
            update(UserOrm).where(UserOrm.id == data.user.id).values(disabled=True)
        )
    assert (await client.get(path, headers=headers)).status_code == 403
    async with AsyncSession(data.engine) as session, session.begin():
        await session.execute(
            update(UserOrm).where(UserOrm.id == data.user.id).values(disabled=False)
        )
    await package_work.close(work)
    await package_work.close(work)
    assert (await client.get(path, headers=headers)).status_code == 401

    work = await package_work.open(
        agent_id=agent_id, orbit_id=data.orbit.id, responsible_user_id=data.user.id
    )
    headers = await _work_token(client, worker, work)
    assert (await client.get(path, headers=headers)).status_code == 200
    await repo.set_agent_membership(
        data.organization.id, data.orbit.id, agent_id, assigned=False
    )
    assert (await client.get(path, headers=headers)).status_code == 401
    with pytest.raises(NotFoundError):
        await package_work.open(
            agent_id=agent_id, orbit_id=data.orbit.id, responsible_user_id=data.user.id
        )
    await repo.set_agent_membership(
        data.organization.id, data.orbit.id, agent_id, assigned=True
    )
    assert (await client.get(path, headers=headers)).status_code == 401


async def test_agent_private_flow_ownership_and_relay_grant_revocation(
    client: AsyncClient,
    seeded_orbit: OrbitFixtureData,
    orbit_agent: tuple[UUID, dict[str, str]],
    package_work: AgentWorkRepository,
    payload: dict[str, str],
    seeded_organization: OrganizationFixtureData,
    new_user: CreateUser,
) -> None:
    data = seeded_orbit
    agent_id, worker = orbit_agent
    relay = await create_relay(data.engine, data.organization.id)
    await RelayRepository(data.engine).record_report(
        relay.id, 0, {"sessions": {"version": 1, "api_versions": [1]}}
    )
    async with AsyncSession(data.engine) as session, session.begin():
        await session.execute(
            update(OrbitOrm)
            .where(OrbitOrm.id == data.orbit.id)
            .values(relay_id=relay.id)
        )
    await OrbitRepository(data.engine).create_orbit_member(
        OrbitMemberCreate(
            user_id=data.user.id, orbit_id=data.orbit.id, role=OrbitRole.MEMBER
        )
    )
    work = await package_work.open(
        agent_id=agent_id, orbit_id=data.orbit.id, responsible_user_id=data.user.id
    )
    headers = await _work_token(client, worker, work)
    path = f"/v1/organizations/{data.organization.id}/orbits/{data.orbit.id}"
    human = await client.post(f"{path}/flows", json={"name": "training"})
    agent = await client.post(
        f"{path}/flows", headers=headers, json={"name": "training"}
    )
    assert human.status_code == agent.status_code == 200
    flow = agent.json()["flow"]
    assert (flow["agent_id"], flow["agent_name"]) == (str(agent_id), payload["name"])
    assert [
        f["id"] for f in (await client.get(f"{path}/flows", headers=headers)).json()
    ] == [flow["id"]]
    session_url = f"{path}/live-sessions/{agent.json()['session']['id']}"
    assert (await client.get(session_url)).status_code == 200
    other_id = await add_organization_user(
        seeded_organization, new_user, OrgRole.MEMBER
    )
    await OrbitRepository(data.engine).create_orbit_member(
        OrbitMemberCreate(
            user_id=other_id, orbit_id=data.orbit.id, role=OrbitRole.MEMBER
        )
    )
    other_person = await UserRepository(data.engine).get_user_by_id(other_id)
    assert other_person is not None
    other_work = await package_work.open(
        agent_id=agent_id, orbit_id=data.orbit.id, responsible_user_id=other_id
    )
    for denied in (
        _headers(other_person),
        await _work_token(client, worker, other_work),
    ):
        assert (await client.get(session_url, headers=denied)).status_code == 404
        assert (
            await client.post(f"{session_url}/end", headers=denied)
        ).status_code == 404
    sessions = (await client.get(f"{path}/live-sessions")).json()
    assert agent.json()["session"]["id"] in {item["id"] for item in sessions}
    assert (
        await client.get(f"{path}/flows/{human.json()['flow']['id']}", headers=headers)
    ).status_code == 404
    token = (await client.post(f"{session_url}/view-token", headers=headers)).json()[
        "token"
    ]
    relay_worker = RelayWorkerHandler()
    human_token = (await client.post(f"{session_url}/view-token")).json()["token"]
    human_verdict = await relay_worker.validate_token(
        relay.id, SessionTokenValidateIn(token=human_token)
    )
    assert human_verdict.active
    assert human_verdict.user_id == data.user.id
    verdict = await relay_worker.validate_token(
        relay.id,
        SessionTokenValidateIn(token=token, launch=True, supports_work_sessions=True),
    )
    assert verdict.active
    assert verdict.user_id == agent_id
    assert verdict.grant_id is not None
    assert (
        await relay_worker.check_grant(
            relay.id, verdict.grant_id, supports_work_sessions=True
        )
    ).work_scoped
    await package_work.close(work)
    assert not (
        await relay_worker.check_grant(
            relay.id, verdict.grant_id, supports_work_sessions=True
        )
    ).active
    org = f"/v1/organizations/{data.organization.id}"
    assert (await client.delete(f"{org}/agents/{agent_id}")).status_code == 204
    assert (await client.post(f"{session_url}/end")).json()["status"] == "ended"


@pytest.fixture
async def artifact_work(
    provider: BucketType,
    client: AsyncClient,
    seeded_collection: CollectionFixtureData,
    orbit_agent: tuple[UUID, dict[str, str]],
    package_work: AgentWorkRepository,
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[UUID, dict[str, str], str]:
    data = seeded_collection
    agent_id, worker = orbit_agent
    await OrbitRepository(data.engine).create_orbit_member(
        OrbitMemberCreate(
            user_id=data.user.id, orbit_id=data.orbit.id, role=OrbitRole.MEMBER
        )
    )
    work = await package_work.open(
        agent_id=agent_id, orbit_id=data.orbit.id, responsible_user_id=data.user.id
    )
    headers = await _work_token(client, worker, work)
    endpoint = "bucket.invalid"
    if provider == BucketType.AZURE:
        endpoint = encrypt(
            "AccountName=checkpointtest;AccountKey=dGVzdA==;"
            "BlobEndpoint=https://bucket.invalid"
        )
        clock = Mock(wraps=datetime)
        clock.now.return_value = datetime(2026, 1, 1, tzinfo=UTC)
        monkeypatch.setattr("luml.clients.azure_storage_client.datetime", clock)
    async with AsyncSession(data.engine) as session, session.begin():
        await session.execute(
            update(BucketSecretOrm)
            .where(BucketSecretOrm.id == data.bucket_secret.id)
            .values(
                type=provider,
                endpoint=endpoint,
                access_key=encrypt("test-access"),
                secret_key=encrypt("test-secret"),
            )
        )
    orbit = f"/v1/organizations/{data.organization.id}/orbits/{data.orbit.id}"
    return work, headers, f"{orbit}/collections/{data.collection.id}/artifacts"


def _artifact_payload(size: int, artifact_type: str = "model") -> dict[str, JsonValue]:
    return {
        "file_name": "agent.luml",
        "file_hash": hashlib.sha256(b"agent").hexdigest(),
        "size": size,
        "extra_values": {},
        "file_index": {},
        "manifest": {
            "artifact_type": artifact_type,
            "variant": "mock",
            "producer_name": "probe",
            "producer_version": "1",
            "producer_tags": [],
            "payload": {},
        },
    }


def _assert_artifact_url(url: str, provider: BucketType, *, agent: bool = True) -> None:
    target = URL(url)
    assert target.host == "bucket.invalid"
    if provider == BucketType.S3:
        assert target.params["X-Amz-Signature"]
        assert target.params["X-Amz-Expires"] == ("900" if agent else "43200")
    else:
        assert target.params["sig"]
        expiry = "00:15:00" if agent else "12:00:00"
        assert target.params["se"] == f"2026-01-01T{expiry}Z"


@pytest.mark.parametrize("provider", [BucketType.S3, BucketType.AZURE])
async def test_agent_artifact_urls_outlive_work_but_new_requests_fail(
    provider: BucketType,
    client: AsyncClient,
    seeded_satellite: SatelliteFixtureData,
    artifact_work: tuple[UUID, dict[str, str], str],
    package_work: AgentWorkRepository,
) -> None:
    work, headers, artifacts = artifact_work
    payload = _artifact_payload(5)
    saved = await client.post(artifacts, headers=headers, json=payload)
    assert saved.is_success, saved.text
    target = saved.json()["upload_details"]
    model = seeded_satellite.model
    download = f"{artifacts}/{model.id}/download-url"
    source = (await client.get(download, headers=headers)).json()["url"]
    _assert_artifact_url(target["url"], provider)
    _assert_artifact_url(source, provider)
    _assert_artifact_url(
        (await client.get(download)).json()["url"], provider, agent=False
    )

    await package_work.close(work)
    assert (await client.get(download, headers=headers)).status_code == 401
    assert (
        await client.post(artifacts, headers=headers, json=payload)
    ).status_code == 401

    bucket = FastAPI()
    uploads: list[bytes] = []

    @bucket.get(f"/test-bucket/{model.bucket_location}")
    async def download_object() -> Response:
        return Response(b"member data")

    @bucket.put(f"/test-bucket/{target['bucket_location']}", status_code=201)
    async def upload_object(request: Request) -> None:
        uploads.append(await request.body())

    async with AsyncClient(transport=ASGITransport(app=bucket)) as transfers:
        uploaded = await transfers.put(
            target["url"], headers=target.get("headers"), content=b"agent"
        )
        assert uploaded.is_success
        assert (await transfers.get(source)).content == b"member data"
    assert uploads == [b"agent"]


@pytest.mark.parametrize("provider", [BucketType.S3, BucketType.AZURE])
async def test_agent_upload_cannot_replace_a_published_artifact(
    provider: BucketType,
    client: AsyncClient,
    artifact_work: tuple[UUID, dict[str, str], str],
) -> None:
    _, headers, artifacts = artifact_work
    saved = await client.post(artifacts, headers=headers, json=_artifact_payload(5))
    assert saved.is_success, saved.text
    target = saved.json()["upload_details"]
    bucket = FastAPI()
    stored: list[bytes] = []

    @bucket.put(f"/test-bucket/{target['bucket_location']}")
    async def put_blob(request: Request) -> Response:
        query = request.query_params
        if provider == BucketType.S3:
            if "if-none-match" in query["X-Amz-SignedHeaders"].split(";"):
                if request.headers.get("If-None-Match") != "*":
                    return Response(status_code=403)
                if stored:
                    return Response(status_code=412)
        elif "w" not in query["sp"] and (stored or "c" not in query["sp"]):
            return Response(status_code=403)
        stored.append(await request.body())
        return Response(status_code=201)

    async with AsyncClient(transport=ASGITransport(app=bucket)) as transfers:
        first = await transfers.put(
            target["url"], headers=target.get("headers"), content=b"agent"
        )
        assert first.is_success
        published = await client.patch(
            f"{artifacts}/{saved.json()['artifact']['id']}",
            headers=headers,
            json={"status": "uploaded"},
        )
        assert published.is_success, published.text
        replay = await transfers.put(
            target["url"], headers=target.get("headers"), content=b"other"
        )
        assert replay.status_code in {403, 412}
        assert (await transfers.put(target["url"], content=b"other")).is_error
    assert stored == [b"agent"]


@pytest.mark.parametrize("provider", [BucketType.S3])
@pytest.mark.parametrize("artifact_type", ["model", "experiment"])
async def test_agent_artifact_is_filed_in_a_collection_for_its_type(
    artifact_type: str,
    client: AsyncClient,
    seeded_collection: CollectionFixtureData,
    artifact_work: tuple[UUID, dict[str, str], str],
) -> None:
    _, headers, artifacts = artifact_work
    saved = await client.post(
        artifacts, headers=headers, json=_artifact_payload(5, artifact_type)
    )
    assert saved.is_success, saved.text
    artifact = saved.json()["artifact"]
    destination = artifact["collection_id"]
    expected_name = seeded_collection.collection.name
    if artifact_type == "experiment":
        assert destination != str(seeded_collection.collection.id)
        expected_name += " (other types)"
    else:
        assert destination == str(seeded_collection.collection.id)
    assert artifact["collection_name"] == expected_name
    assert f"collection-{destination}/" in artifact["bucket_location"]
    orbit = artifacts.split("/collections/")[0]
    updated = await client.patch(
        f"{orbit}/collections/{destination}/artifacts/{artifact['id']}",
        headers=headers,
        json={"status": "uploaded"},
    )
    assert updated.is_success, updated.text
    assert updated.json()["collection_name"] == expected_name


@pytest.mark.parametrize("provider", [BucketType.S3, BucketType.AZURE])
async def test_multipart_grants_are_only_for_the_creating_work_and_large_uploads(
    provider: BucketType,
    client: AsyncClient,
    seeded_collection: CollectionFixtureData,
    orbit_agent: tuple[UUID, dict[str, str]],
    artifact_work: tuple[UUID, dict[str, str], str],
    package_work: AgentWorkRepository,
) -> None:
    _, headers, artifacts = artifact_work
    data = seeded_collection
    agent_id, worker = orbit_agent
    other_work = await package_work.open(
        agent_id=agent_id, orbit_id=data.orbit.id, responsible_user_id=data.user.id
    )
    other_headers = await _work_token(client, worker, other_work)
    multipart = "/v1/bucket-secrets/upload/multipart"
    large = 501 * 1024**2
    for creator, requester, size in (
        (None, headers, large),
        (headers, other_headers, large),
        (headers, None, large),
        (headers, headers, 500 * 1024**2),
    ):
        created = await client.post(
            artifacts, headers=creator, json=_artifact_payload(size)
        )
        assert created.is_success, created.text
        target = created.json()["upload_details"]
        body = {
            "bucket_id": target["bucket_secret_id"],
            "bucket_location": target["bucket_location"],
            "size": size,
            "upload_id": "pending" if provider == BucketType.S3 else None,
        }
        response = await client.post(multipart, headers=requester, json=body)
        assert response.status_code == 403
        if creator is None:
            owner = await client.post(multipart, json=body)
            assert owner.is_success, owner.text
            _assert_artifact_url(owner.json()["complete_url"], provider, agent=False)


@pytest.mark.parametrize("provider", [BucketType.S3, BucketType.AZURE])
async def test_work_can_finish_multipart_artifact_upload(
    provider: BucketType,
    client: AsyncClient,
    orbit_agent: tuple[UUID, dict[str, str]],
    artifact_work: tuple[UUID, dict[str, str], str],
    package_work: AgentWorkRepository,
) -> None:
    work, headers, path = artifact_work
    _, worker = orbit_agent
    size = 501 * 1024**2
    created = await client.post(path, headers=headers, json=_artifact_payload(size))
    assert created.is_success, created.text
    target = created.json()["upload_details"]
    assert target["multipart"]
    body = {
        "bucket_id": target["bucket_secret_id"],
        "bucket_location": target["bucket_location"],
        "size": size,
    }
    bucket = FastAPI()
    uploaded: list[bytes] = []
    completed: list[bytes] = []

    @bucket.api_route(
        f"/test-bucket/{target['bucket_location']}", methods=["POST", "PUT"]
    )
    async def store(request: Request) -> Response:
        assert "Authorization" not in request.headers
        query = request.query_params
        if "uploads" in query:
            return Response(
                "<InitiateMultipartUploadResult><UploadId>pending</UploadId></InitiateMultipartUploadResult>"
            )
        if "partNumber" in query or query.get("comp") == "block":
            uploaded.append(await request.body())
            return Response(headers={"ETag": "part-etag"})
        completed.append(await request.body())
        return Response(status_code=200)

    async with AsyncClient(transport=ASGITransport(app=bucket)) as transfers:
        if provider == BucketType.S3:
            _assert_artifact_url(target["url"], provider)
            initiation = await transfers.post(target["url"])
            assert initiation.is_success
            assert "pending" in initiation.text
            body["upload_id"] = "pending"
        multipart = "/v1/bucket-secrets/upload/multipart"
        invalid_id = None if provider == BucketType.S3 else "unexpected"
        invalid = await client.post(
            multipart, headers=headers, json={**body, "upload_id": invalid_id}
        )
        assert invalid.status_code == 422
        assert (
            await client.post(multipart, headers=worker, json=body)
        ).status_code == 403
        assert (
            await client.post(
                multipart, headers=headers, json={**body, "size": size + 1}
            )
        ).status_code == 403
        response = await client.post(multipart, headers=headers, json=body)
        assert response.is_success, response.text
        details = response.json()
        retry = await client.post(multipart, headers=headers, json=body)
        assert retry.is_success, retry.text
        completion = URL(details["complete_url"])
        if provider == BucketType.S3:
            assert "if-none-match" in completion.params["X-Amz-SignedHeaders"].split(
                ";"
            )
            assert details["complete_headers"]["If-None-Match"] == "*"
            changed = await client.post(
                multipart, headers=headers, json={**body, "upload_id": "different"}
            )
            assert changed.status_code == 403
        else:
            for url in [completion, *(URL(part["url"]) for part in details["parts"])]:
                assert url.params["sp"] == "c"
                assert url.params["sv"] >= "2026-04-06"
        await package_work.close(work)
        assert (
            await client.post(multipart, headers=headers, json=body)
        ).status_code == 401
        for part in details["parts"]:
            _assert_artifact_url(part["url"], provider)
            result = await transfers.put(
                part["url"], content=str(part["part_number"]).encode()
            )
            assert result.headers["etag"] == "part-etag"
        assert sum(part["part_size"] for part in details["parts"]) == size
        assert uploaded == [
            str(number + 1).encode() for number in range(len(details["parts"]))
        ]
        complete = "PUT" if provider == BucketType.AZURE else "POST"
        _assert_artifact_url(details["complete_url"], provider)
        assert (
            await transfers.request(
                complete,
                details["complete_url"],
                headers=details.get("complete_headers"),
                content=b"<manifest/>",
            )
        ).is_success
        assert completed == [b"<manifest/>"]


async def test_work_is_bound_to_the_agent_and_revoked_on_repair(
    client: AsyncClient,
    seeded_orbit: OrbitFixtureData,
    orbit_agent: tuple[UUID, dict[str, str]],
    package_work: AgentWorkRepository,
    payload: dict[str, str],
) -> None:
    data = seeded_orbit
    agent_id, worker = orbit_agent
    agents = f"/v1/organizations/{data.organization.id}/agents"
    orbit = f"/v1/organizations/{data.organization.id}/orbits/{data.orbit.id}"
    async with AsyncSession(data.engine) as session, session.begin():
        await session.execute(
            update(OrganizationOrm)
            .where(OrganizationOrm.id == data.organization.id)
            .values(registered_limit_overrides={"agents": 2})
        )
    other = (await client.post(agents, json=payload)).json()
    other_key = {"Authorization": f"Bearer {other['pairing_key']}"}
    assert (
        await client.post("/pct/v1/pair", headers=other_key, json=MOCK_DECLARATION)
    ).status_code == 200
    assert (
        await client.put(f"{orbit}/agents/{other['agent']['id']}")
    ).status_code == 204
    await OrbitRepository(data.engine).create_orbit_member(
        OrbitMemberCreate(
            user_id=data.user.id, orbit_id=data.orbit.id, role=OrbitRole.MEMBER
        )
    )
    work = await package_work.open(
        agent_id=agent_id, orbit_id=data.orbit.id, responsible_user_id=data.user.id
    )
    fetch = f"/agents/v1/work/{work}/token"
    assert (await client.post(fetch, headers=other_key)).status_code == 404
    token = await _work_token(client, worker, work)
    assert (await client.get(orbit, headers=token)).status_code == 200
    replacement = (await client.post(f"{agents}/{agent_id}/re-pair")).json()
    assert (await client.get(orbit, headers=token)).status_code == 401
    assert (await client.post(fetch, headers=worker)).status_code == 401
    new_key = {"Authorization": f"Bearer {replacement['pairing_key']}"}
    assert (
        await client.post("/pct/v1/pair", headers=new_key, json=MOCK_DECLARATION)
    ).status_code == 200
    assert (await client.post(fetch, headers=new_key)).status_code == 404
    async with another_instance() as other:
        assert (await other.get(orbit, headers=token)).status_code == 401


async def test_work_token_counts_only_for_its_own_work(
    client: AsyncClient,
    seeded_organization: OrganizationFixtureData,
    seeded_orbit: OrbitFixtureData,
    orbit_agent: tuple[UUID, dict[str, str]],
    package_work: AgentWorkRepository,
    new_user: CreateUser,
) -> None:
    data = seeded_orbit
    agent_id, worker = orbit_agent
    relay = await create_relay(data.engine, data.organization.id)
    await RelayRepository(data.engine).record_report(
        relay.id, 0, {"sessions": {"version": 1, "api_versions": [1]}}
    )
    async with AsyncSession(data.engine) as session, session.begin():
        await session.execute(
            update(OrbitOrm)
            .where(OrbitOrm.id == data.orbit.id)
            .values(relay_id=relay.id)
        )
    other_id = await add_organization_user(
        seeded_organization, new_user, OrgRole.MEMBER
    )
    for user_id in (data.user.id, other_id):
        await OrbitRepository(data.engine).create_orbit_member(
            OrbitMemberCreate(
                user_id=user_id, orbit_id=data.orbit.id, role=OrbitRole.MEMBER
            )
        )
    first = await package_work.open(
        agent_id=agent_id, orbit_id=data.orbit.id, responsible_user_id=data.user.id
    )
    second = await package_work.open(
        agent_id=agent_id, orbit_id=data.orbit.id, responsible_user_id=other_id
    )
    first_token = await _work_token(client, worker, first)
    second_token = await _work_token(client, worker, second)
    flows = f"/v1/organizations/{data.organization.id}/orbits/{data.orbit.id}/flows"
    created = await client.post(
        flows,
        headers=first_token | {"X-Agent-Work-ID": str(second)},
        json={"name": "first", "work_id": str(second), "user_id": str(other_id)},
    )
    assert created.status_code == 200, created.text
    flow = created.json()["flow"]
    assert (flow["user_id"], flow["agent_id"]) == (str(data.user.id), str(agent_id))
    listed = await client.get(flows, headers=first_token)
    assert [row["id"] for row in listed.json()] == [flow["id"]]
    assert (await client.get(flows, headers=second_token)).json() == []


async def test_work_token_is_replaced_and_bound_to_its_orbit_key_and_agent(
    client: AsyncClient,
    seeded_orbit: OrbitFixtureData,
    orbit_agent: tuple[UUID, dict[str, str]],
    package_work: AgentWorkRepository,
) -> None:
    data = seeded_orbit
    agent_id, worker = orbit_agent
    org = f"/v1/organizations/{data.organization.id}"
    path = f"{org}/orbits/{data.orbit.id}"
    orbits = OrbitRepository(data.engine)
    await orbits.create_orbit_member(
        OrbitMemberCreate(
            user_id=data.user.id, orbit_id=data.orbit.id, role=OrbitRole.MEMBER
        )
    )
    work = await package_work.open(
        agent_id=agent_id, orbit_id=data.orbit.id, responsible_user_id=data.user.id
    )
    replaced = await _work_token(client, worker, work)
    token = await _work_token(client, worker, work)
    assert (await client.get(path, headers=replaced)).status_code == 401
    assert (await client.get(path, headers=token)).status_code == 200
    assert (await client.get("/pct/v1/setup", headers=token)).status_code == 403
    assert (
        await client.post(f"/agents/v1/work/{work}/token", headers=token)
    ).status_code == 403

    other_orbit = await orbits.create_orbit(
        data.organization.id,
        OrbitCreateIn(
            name="Other",
            bucket_secret_id=data.bucket_secret.id,
            members=[
                OrbitMemberCreateSimple(user_id=data.user.id, role=OrbitRole.MEMBER)
            ],
            agent_ids={agent_id},
        ),
    )
    assert other_orbit is not None
    other_path = f"{org}/orbits/{other_orbit.id}"
    assert (await client.get(other_path, headers=token)).status_code == 403

    async with AsyncSession(data.engine) as session, session.begin():
        key_hash = await session.scalar(
            select(AgentOrm.api_key_hash).where(AgentOrm.id == agent_id)
        )
        await session.execute(
            update(AgentOrm).where(AgentOrm.id == agent_id).values(api_key_hash="new")
        )
    assert (await client.get(path, headers=token)).status_code == 401
    async with AsyncSession(data.engine) as session, session.begin():
        await session.execute(
            update(AgentOrm)
            .where(AgentOrm.id == agent_id)
            .values(api_key_hash=key_hash)
        )
    async with another_instance() as other:
        assert (await other.get(path, headers=token)).status_code == 200
        assert (await client.post(f"{org}/agents/{agent_id}/retire")).is_success
        assert (await other.get(path, headers=token)).status_code == 401


async def test_agent_authorship_on_collections_secrets_satellites_and_track_stages(
    client: AsyncClient,
    seeded_organization: OrganizationFixtureData,
    seeded_orbit: OrbitFixtureData,
    orbit_agent: tuple[UUID, dict[str, str]],
    package_work: AgentWorkRepository,
    payload: dict[str, str],
    new_user: CreateUser,
) -> None:
    data = seeded_orbit
    agent_id, worker = orbit_agent
    member_id = await add_organization_user(
        seeded_organization, new_user, OrgRole.MEMBER
    )
    await OrbitRepository(data.engine).create_orbit_member(
        OrbitMemberCreate(
            user_id=member_id, orbit_id=data.orbit.id, role=OrbitRole.MEMBER
        )
    )
    work = await package_work.open(
        agent_id=agent_id, orbit_id=data.orbit.id, responsible_user_id=member_id
    )
    headers = await _work_token(client, worker, work)
    org = f"/v1/organizations/{data.organization.id}"
    orbit = f"{org}/orbits/{data.orbit.id}"
    resources = {
        "collections": {"name": "models", "description": "", "type": "model"},
        "secrets": {"name": "sample", "value": "test fixture"},
        "satellites": {"name": "runner"},
        "tracks": {"name": "stable", "artifact_type": "model", "stages": ["review"]},
    }
    paths = []
    satellite_key = ""
    for resource, body in resources.items():
        reply = await client.post(f"{orbit}/{resource}", json=body, headers=headers)
        assert reply.is_success, reply.text
        record = reply.json()["satellite"] if resource == "satellites" else reply.json()
        assert record["created_by_agent"] == payload["name"]
        if resource == "satellites":
            satellite_key = reply.json()["api_key"]
        if resource == "tracks":
            assert record["stages"][0]["created_by_agent"] == payload["name"]
        paths.append(f"{orbit}/{resource}/{record['id']}")
    worker_key = {"Authorization": f"Bearer {satellite_key}"}
    private = (
        await client.post(
            f"{orbit}/secrets", json={"name": "private", "value": "owner-only"}
        )
    ).json()
    listing = await client.get("/satellites/v1/secrets", headers=worker_key)
    assert listing.is_success
    assert {row["name"]: row["value"] for row in listing.json()} == {
        "sample": "",
        "private": "",
    }
    assert (
        await client.get(f"/satellites/v1/secrets/{private['id']}", headers=worker_key)
    ).status_code == 403
    callback = "/satellites/v1/deployments/inference-access"
    key = (await APIKeyHandler().create_user_api_key(member_id)).key
    assert (
        await client.post(callback, headers=worker_key, json={"api_key": key})
    ).json() == {"authorized": True}
    human_satellite = (
        await client.post(f"{orbit}/satellites", json={"name": "shared"})
    ).json()
    human_worker = {"Authorization": f"Bearer {human_satellite['api_key']}"}
    agent_key = worker["Authorization"].removeprefix("Bearer ")
    work_token = headers["Authorization"].removeprefix("Bearer ")
    for api_key, allowed in (
        (agent_key, False),
        ("work_made-up", False),
        (work_token, True),
    ):
        assert (
            await client.post(callback, headers=human_worker, json={"api_key": api_key})
        ).json() == {"authorized": allowed}
    assert (await client.post(f"{org}/agents/{agent_id}/re-pair")).is_success
    assert (
        await client.post(
            f"{orbit}/secrets", json={"name": "new", "value": "new secret"}
        )
    ).is_success
    assert (
        await client.get("/satellites/v1/secrets", headers=worker_key)
    ).status_code == 401
    assert (
        await client.post(
            callback,
            headers=human_worker,
            json={"api_key": work_token},
        )
    ).json() == {"authorized": False}
    assert (await client.delete(f"{org}/agents/{agent_id}")).status_code == 204
    for path in paths:
        assert (await client.get(path)).json()["created_by_agent"] == payload["name"]
