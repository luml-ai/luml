import asyncio
import hmac
import os
import socket
import sys
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta, tzinfo
from pathlib import Path
from uuid import UUID, uuid7

import pytest
import uvicorn
from fastapi import Request, Response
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
from starlette.middleware.base import RequestResponseEndpoint

from tests.support.builders import create_sibling_organization
from tests.support.seeds import OrganizationFixtureData


def _headers(user: User) -> dict[str, str]:
    token = AuthHandler(config.AUTH_SECRET_KEY)._create_tokens(user).access_token
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def app(
    seeded_organization: OrganizationFixtureData, monkeypatch: pytest.MonkeyPatch
) -> AppService:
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
        "llm": None,
        "client_version": None,
        "capabilities": {},
        "paired_at": None,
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
    pair = "/agents/v1/pair"
    poll = "/agents/v1/poll"
    assert (await client.post(pair, json=declaration)).status_code == 403
    replacement = (await client.post(f"{path}/{agent_id}/regenerate-key")).json()
    old = {"Authorization": f"Bearer {key}"}
    assert (await client.post(pair, headers=old, json=declaration)).status_code == 401
    assert (await client.post(poll, headers=old)).status_code == 401
    worker = {"Authorization": f"Bearer {replacement['pairing_key']}"}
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
    assert (await client.get(path)).json() == [redeclared.json()]

    async with AsyncSession(seeded_organization.engine) as session, session.begin():
        await session.execute(
            update(AgentOrm)
            .where(AgentOrm.id == UUID(agent_id))
            .values(retired_at=datetime.now(UTC))
        )
    assert (
        await client.post(pair, headers=worker, json=declaration)
    ).status_code == 401
    assert (await client.post(poll, headers=worker)).status_code == 401
    assert (await client.get(path)).json()[0]["status"] == "retired"


@pytest.fixture
async def live_platform(app: AppService) -> AsyncIterator[tuple[str, asyncio.Event]]:
    polled = asyncio.Event()

    @app.middleware("http")
    async def observe_poll(
        request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        response = await call_next(request)
        if request.url.path == "/agents/v1/poll" and response.status_code == 204:
            polled.set()
        return response

    app_socket = socket.socket()
    app_socket.bind(("127.0.0.1", 0))
    app_socket.listen()
    platform = f"http://127.0.0.1:{app_socket.getsockname()[1]}"
    server = uvicorn.Server(uvicorn.Config(app, lifespan="off", log_config=None))
    serving = asyncio.create_task(server.serve(sockets=[app_socket]))
    try:
        yield platform, polled
    finally:
        server.should_exit = True
        await serving
        app_socket.close()


class AfterMissedPolls:
    @staticmethod
    def now(tz: tzinfo | None = None) -> datetime:
        return datetime.now(tz) + timedelta(minutes=3)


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
                clock.setattr("luml.models.organization.datetime", AfterMissedPolls)
                [offline] = (await admin.get(path)).json()
                assert offline == {**online, "status": "offline"}
