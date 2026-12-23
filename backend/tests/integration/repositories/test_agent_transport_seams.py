from datetime import UTC, datetime
from unittest.mock import AsyncMock
from uuid import UUID

import pytest
from luml.infra import agent_transports
from luml.infra.agent_transports import PRISMA_CLIENT, AgentTarget
from luml.models import AgentMessageOrm, AgentOrm
from luml.repositories import users
from luml.repositories.skills import setup_changed
from luml.repositories.users import UserRepository
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from tests.support.seeds import OrganizationFixtureData


async def _add_agents(
    engine: AsyncEngine, organization_id: UUID
) -> dict[str, AgentOrm]:
    now = datetime.now(UTC)
    agents = {
        "paired client": AgentOrm(api_key_hash="paired", paired_at=now),
        "unpaired client": AgentOrm(api_key_hash="unpaired"),
        "sandbox": AgentOrm(transport="sandbox"),
        "retired sandbox": AgentOrm(transport="sandbox", retired_at=now),
    }
    async with (
        AsyncSession(engine, expire_on_commit=False) as session,
        session.begin(),
    ):
        for agent in agents.values():
            agent.organization_id = organization_id
            session.add(agent)
    return agents


@pytest.fixture
def released(monkeypatch: pytest.MonkeyPatch) -> list[AgentTarget]:
    targets: list[AgentTarget] = []

    async def release(target: AgentTarget) -> None:
        targets.append(target)

    monkeypatch.setattr(agent_transports, "release", release)
    return targets


async def test_setup_change_reaches_paired_clients_and_active_other_transports(
    seeded_organization: OrganizationFixtureData,
) -> None:
    engine = seeded_organization.engine
    agents = await _add_agents(engine, seeded_organization.organization.id)
    async with AsyncSession(engine) as session, session.begin():
        woken = await setup_changed(session, [a.id for a in agents.values()])
    expected = {agents["paired client"].id, agents["sandbox"].id}
    assert {target.id for target in woken} == expected
    async with AsyncSession(engine) as session:
        staged = set(await session.scalars(select(AgentMessageOrm.agent_id)))
    assert staged == expected


@pytest.mark.parametrize("deletion", ["organization", "account"])
async def test_organization_deletion_releases_agents_beyond_the_gateway(
    seeded_organization: OrganizationFixtureData,
    released: list[AgentTarget],
    monkeypatch: pytest.MonkeyPatch,
    deletion: str,
) -> None:
    data = seeded_organization
    agents = await _add_agents(data.engine, data.organization.id)
    disconnect = AsyncMock()
    monkeypatch.setattr(users, "disconnect_organization", disconnect)
    repository = UserRepository(data.engine)
    if deletion == "organization":
        assert await repository.delete_organization(data.organization.id)
    else:
        await repository.delete_user(data.user.id)
    disconnect.assert_any_await(data.organization.id)
    assert released == [AgentTarget(agents["sandbox"].id, "sandbox")]
    assert all(target.transport != PRISMA_CLIENT for target in released)
