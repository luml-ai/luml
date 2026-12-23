import asyncio
from datetime import UTC, datetime, timedelta, tzinfo
from unittest.mock import AsyncMock
from uuid import UUID

import pytest
from httpx2 import AsyncClient, Response
from luml.infra import agent_gateway
from luml.infra.agent_transports import ONLINE_WINDOW
from luml.models import AgentMessageOrm, AgentOrm
from luml.repositories import agent_messages
from luml.repositories.agent_messages import AgentMessageQueue
from luml.repositories.users import UserRepository
from luml.schemas.organization import OrganizationMemberCreate, OrgRole
from luml.schemas.user import CreateUser
from luml.settings import config
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from tests.integration.api import test_agents
from tests.support.builders import create_sibling_organization
from tests.support.seeds import OrganizationFixtureData

app = test_agents.app
client = test_agents.client
payload = test_agents.payload
RELEASE = {"version": "1.10"}
type UpdateAgent = tuple[str, dict[str, str]]


@pytest.fixture
async def agent(
    client: AsyncClient,
    seeded_organization: OrganizationFixtureData,
    payload: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> UpdateAgent:
    monkeypatch.setattr(config, "PRISMA_CLIENT_VERSION", "1.10")
    path = f"/v1/organizations/{seeded_organization.organization.id}/agents"
    created = await client.post(path, json=payload)
    assert created.status_code == 201
    body = created.json()
    return f"{path}/{body['agent']['id']}", {
        "Authorization": f"Bearer {body['pairing_key']}"
    }


async def pair(
    client: AsyncClient,
    worker: dict[str, str],
    version: str = "1.9",
    capability: int | None = 1,
) -> Response:
    response = await client.post(
        "/pct/v1/pair",
        headers=worker,
        json={
            "harness": "mock",
            "llm": None,
            "client_version": version,
            "capabilities": {}
            if capability is None
            else {"update": {"version": capability}},
        },
    )
    assert response.status_code == 200
    return response


async def test_requires_supported_capability_newer_release_and_active_pairing(
    client: AsyncClient,
    agent: UpdateAgent,
) -> None:
    path, worker = agent
    action = path + "/update-client"
    assert (await client.post(action, json=RELEASE)).status_code == 409
    for version, capability in [
        ("1.9", None),
        ("1.9", 2),
        ("1.10.0", 1),
        ("1.11", 1),
        ("custom", 1),
    ]:
        assert (await pair(client, worker, version, capability)).json()[
            "client_update"
        ] is None
        assert (await client.post(action, json=RELEASE)).status_code == 409
    available = {"status": "available", "reason": None, "version": "1.10"}
    assert (await pair(client, worker, "1.10rc1")).json()["client_update"] == available
    assert (await client.post(action, json={"version": "1.8"})).status_code == 409
    assert (await client.post("/pct/v1/poll", headers=worker)).status_code == 204
    assert (await client.post(path + "/retire")).json()["client_update"] is None
    assert (await client.post(action, json=RELEASE)).status_code == 409


async def test_requires_management_permission_and_online_presence(
    client: AsyncClient,
    agent: UpdateAgent,
    seeded_organization: OrganizationFixtureData,
    new_user: CreateUser,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path, worker = agent
    data = seeded_organization
    profile = (await pair(client, worker)).json()
    agent_id = UUID(profile["id"])
    action = path + "/update-client"
    users = UserRepository(data.engine)
    member = await users.create_user(
        new_user.model_copy(update={"email": "member@x.io"})
    )
    await users.create_organization_member(
        OrganizationMemberCreate(
            organization_id=data.organization.id, user_id=member.id, role=OrgRole.MEMBER
        )
    )
    assert (
        await client.get(path, headers=test_agents._headers(member))
    ).json() == profile
    assert (
        await client.post(action, json=RELEASE, headers=test_agents._headers(member))
    ).status_code == 403
    sibling = await create_sibling_organization(data.engine, data.user.id)
    assert (
        await client.post(
            f"/v1/organizations/{sibling.id}/agents/{agent_id}/update-client",
            json=RELEASE,
        )
    ).status_code == 404
    async with AsyncSession(data.engine) as session, session.begin():
        await session.execute(
            update(AgentOrm)
            .where(AgentOrm.id == agent_id)
            .values(
                last_seen_at=datetime.now(UTC) - ONLINE_WINDOW - timedelta(minutes=3)
            )
        )
    assert (await client.post(action, json=RELEASE)).status_code == 409
    monkeypatch.setattr(
        agent_gateway, "connected_agents", AsyncMock(return_value={agent_id})
    )
    response = await client.post(action, json=RELEASE)
    assert response.status_code == 200
    assert response.json()["status"] == "online"


async def test_concurrent_requests_redelivery_rollback_failure_and_retry(
    client: AsyncClient,
    agent: UpdateAgent,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path, worker = agent
    await pair(client, worker)
    wake = AsyncMock()
    monkeypatch.setattr(agent_gateway, "wake_agent", wake)
    action = path + "/update-client"
    responses = await asyncio.gather(
        client.post(action, json=RELEASE), client.post(action, json=RELEASE)
    )
    assert [r.status_code for r in responses] == [200, 200]
    assert [r.json()["client_update"]["status"] for r in responses] == ["updating"] * 2
    wake.assert_awaited_once()
    poll = "/pct/v1/poll"
    [message] = (await client.post(poll, headers=worker)).json()
    assert message == {
        "id": message["id"],
        "type": "update",
        "key": "client",
        "content": {"target": "client", "version": "1.10"},
    }
    assert (await client.post(poll, headers=worker)).json() == [message]
    assert (await pair(client, worker, "1.10")).json()["client_update"] is None
    await pair(client, worker, "1.9")
    confirm = f"/pct/v1/messages/{message['id']}/confirm"
    failure = {"status": "failed", "reason": "Could not save the selected version"}
    for _ in range(2):
        assert (
            await client.post(confirm, headers=worker, json=failure)
        ).status_code == 204
    profile = (await client.get(path)).json()
    assert profile["client_version"] == "1.9"
    assert profile["client_update"] == {**failure, "version": "1.10"}
    with monkeypatch.context() as equivalent:
        equivalent.setattr(config, "PRISMA_CLIENT_VERSION", "1.10.0")
        assert (await client.get(path)).json()["client_update"] == {
            **failure,
            "version": "1.10.0",
        }
    assert (await client.post(action, json=RELEASE)).json()["client_update"][
        "status"
    ] == "updating"
    [retry] = (await client.post(poll, headers=worker)).json()
    assert retry["id"] != message["id"]
    await pair(client, worker, "1.10")
    assert (
        await client.post(
            f"/pct/v1/messages/{retry['id']}/confirm",
            headers=worker,
            json={"status": "done"},
        )
    ).status_code == 204
    assert (await client.get(path)).json()["client_update"] is None
    assert (await pair(client, worker)).json()["client_update"]["status"] == "available"


async def test_expiry_false_success_and_key_rotation(
    client: AsyncClient,
    agent: UpdateAgent,
    engine: AsyncEngine,
) -> None:
    path, worker = agent
    await pair(client, worker)
    action = path + "/update-client"
    await client.post(action, json=RELEASE)
    async with AsyncSession(engine) as session, session.begin():
        await session.execute(
            update(AgentMessageOrm)
            .where(AgentMessageOrm.agent_id == UUID(path.rsplit("/", 1)[1]))
            .values(expires_at=datetime.now(UTC) - timedelta(days=1))
        )
    queue = AgentMessageQueue(engine)
    await queue.maintain()
    assert (await client.get(path)).json()["client_update"][
        "reason"
    ] == "The update request was not delivered."
    await client.post(action, json=RELEASE)
    [unverified] = (await client.post("/pct/v1/poll", headers=worker)).json()
    confirm = f"/pct/v1/messages/{unverified['id']}/confirm"
    await client.post(confirm, headers=worker, json={"status": "done"})
    assert (await client.get(path)).json()["client_update"]["status"] == "failed"
    await client.post(action, json=RELEASE)
    replacement = (await client.post(path + "/re-pair")).json()
    assert replacement["agent"]["client_update"] is None
    assert (await client.post("/pct/v1/poll", headers=worker)).status_code == 401
    worker = {"Authorization": f"Bearer {replacement['pairing_key']}"}
    await queue.maintain()
    assert (await pair(client, worker)).json()["client_update"]["status"] == "available"
    assert (await client.post("/pct/v1/poll", headers=worker)).status_code == 204


async def test_busy_agent_can_finish_a_picked_up_update_after_its_original_deadline(
    client: AsyncClient,
    agent: UpdateAgent,
    engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path, worker = agent
    await pair(client, worker)
    await client.post(path + "/update-client", json=RELEASE)
    poll = "/pct/v1/poll"
    [message] = (await client.post(poll, headers=worker)).json()
    future = datetime.now(UTC)

    class Later:
        @staticmethod
        def now(tz: tzinfo | None = None) -> datetime:
            return future

    monkeypatch.setattr(agent_messages, "datetime", Later)
    for _ in range(3):
        future += timedelta(hours=20)
        await AgentMessageQueue(engine).maintain()
        assert (await client.post(poll, headers=worker)).json() == [message]
    assert (await client.get(path)).json()["client_update"]["status"] == "updating"
    await pair(client, worker, RELEASE["version"])
    response = await client.post(
        f"/pct/v1/messages/{message['id']}/confirm",
        headers=worker,
        json={"status": "done"},
    )
    assert response.status_code == 204
    assert (await client.get(path)).json()["client_update"] is None


async def test_update_fails_when_the_agent_stops_polling_after_picking_it_up(
    client: AsyncClient,
    agent: UpdateAgent,
    engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path, worker = agent
    await pair(client, worker)
    await client.post(path + "/update-client", json=RELEASE)
    [message] = (await client.post("/pct/v1/poll", headers=worker)).json()
    future = datetime.now(UTC) + timedelta(days=2)

    class Later:
        @staticmethod
        def now(tz: tzinfo | None = None) -> datetime:
            return future

    monkeypatch.setattr(agent_messages, "datetime", Later)
    await AgentMessageQueue(engine).maintain()
    assert (await client.get(path)).json()["client_update"] == {
        "status": "failed",
        "version": RELEASE["version"],
        "reason": agent_messages.STOPPED_RESPONDING,
    }
    assert (
        await client.post(
            f"/pct/v1/messages/{message['id']}/confirm",
            headers=worker,
            json={"status": "done"},
        )
    ).status_code == 404
