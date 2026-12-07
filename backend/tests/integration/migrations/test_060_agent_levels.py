from uuid import UUID, uuid4

import pytest
from luml.models import AgentOrm, OrganizationOrm
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from tests.support.alembic import run_alembic


async def _create_organization(engine: AsyncEngine) -> UUID:
    async with AsyncSession(engine) as session, session.begin():
        organization = OrganizationOrm(name="Levels migration")
        session.add(organization)
        await session.flush()
        return organization.id


async def _insert_agent(engine: AsyncEngine, organization_id: UUID) -> UUID:
    async with engine.begin() as connection:
        return await connection.scalar(
            text(
                "INSERT INTO agents (id, organization_id) "
                "VALUES (:id, :organization_id) RETURNING id"
            ),
            {"id": uuid4(), "organization_id": organization_id},
        )


async def _agent_columns(engine: AsyncEngine) -> set[str]:
    async with engine.connect() as connection:
        return set(
            await connection.scalars(
                text(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_name = 'agents'"
                )
            )
        )


async def test_existing_agents_become_organization_level_and_downgrade_works(
    engine: AsyncEngine,
) -> None:
    organization_id = await _create_organization(engine)
    await run_alembic(engine, "downgrade", "059")
    assert {"level", "orbit_id", "user_id"}.isdisjoint(await _agent_columns(engine))
    existing = await _insert_agent(engine, organization_id)

    await run_alembic(engine, "upgrade", "head")
    async with AsyncSession(engine) as session:
        agent = await session.get(AgentOrm, existing)
        assert agent is not None
        assert (agent.level, agent.orbit_id, agent.user_id) == (
            "organization",
            None,
            None,
        )
    with pytest.raises(IntegrityError, match="agents_level"):
        async with engine.begin() as connection:
            await connection.execute(
                text(
                    "INSERT INTO agents (id, organization_id, level) "
                    "VALUES (:id, :organization_id, 'team')"
                ),
                {"id": uuid4(), "organization_id": organization_id},
            )

    await run_alembic(engine, "downgrade", "059")
    assert {"level", "orbit_id", "user_id"}.isdisjoint(await _agent_columns(engine))
    assert await _insert_agent(engine, organization_id)
