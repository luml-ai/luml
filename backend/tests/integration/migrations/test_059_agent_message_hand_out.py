from uuid import UUID, uuid4

from luml.models import AgentOrm, OrganizationOrm
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from tests.support.alembic import run_alembic


async def _create_agent(engine: AsyncEngine) -> UUID:
    async with AsyncSession(engine) as session, session.begin():
        organization = OrganizationOrm(name="Hand-out migration")
        session.add(organization)
        await session.flush()
        agent = AgentOrm(organization_id=organization.id, api_key_hash="key")
        session.add(agent)
        await session.flush()
        return agent.id


async def _insert_message(engine: AsyncEngine, agent_id: UUID, status: str) -> UUID:
    async with engine.begin() as connection:
        return await connection.scalar(
            text(
                "INSERT INTO agent_messages "
                "(id, agent_id, package, type, content, expires_at, status) "
                "VALUES (:id, :agent_id, 'luml', 'update', '{}', NULL, :status) "
                "RETURNING id"
            ),
            {"id": uuid4(), "agent_id": agent_id, "status": status},
        )


async def _delete_and_report(engine: AsyncEngine, message_id: UUID) -> str:
    async with engine.begin() as connection:
        await connection.execute(
            text("DELETE FROM agent_messages WHERE id = :id"), {"id": message_id}
        )
        return await connection.scalar(
            text("SELECT status FROM agent_message_outcomes WHERE id = :id"),
            {"id": message_id},
        )


async def test_upgrade_gives_handed_out_updates_an_expiry_and_downgrade_works(
    engine: AsyncEngine,
) -> None:
    agent_id = await _create_agent(engine)
    await run_alembic(engine, "downgrade", "058")
    handed_out = await _insert_message(engine, agent_id, "failed")

    await run_alembic(engine, "upgrade", "head")
    async with engine.connect() as connection:
        row = (
            await connection.execute(
                text(
                    "SELECT handed_out_at IS NOT NULL, expires_at > now() "
                    "FROM agent_messages WHERE id = :id"
                ),
                {"id": handed_out},
            )
        ).one()
    assert tuple(row) == (True, True)
    assert await _delete_and_report(engine, handed_out) == "failed"

    await run_alembic(engine, "downgrade", "058")
    legacy = await _insert_message(engine, agent_id, "failed")
    assert await _delete_and_report(engine, legacy) == "not delivered"
