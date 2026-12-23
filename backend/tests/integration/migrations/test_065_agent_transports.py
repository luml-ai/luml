from uuid import uuid7

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.support.alembic import run_alembic


async def _transport_column(engine: AsyncEngine) -> str | None:
    async with engine.connect() as connection:
        return await connection.scalar(
            text(
                "SELECT is_nullable FROM information_schema.columns "
                "WHERE table_schema = 'public' AND table_name = 'agents' "
                "AND column_name = 'transport'"
            )
        )


async def test_agent_transport_upgrades_and_downgrades(engine: AsyncEngine) -> None:
    assert await _transport_column(engine) == "NO"

    await run_alembic(engine, "downgrade", "064")
    assert await _transport_column(engine) is None
    organization_id, agent_id = uuid7(), uuid7()
    async with engine.begin() as connection:
        await connection.execute(
            text("INSERT INTO organizations (id, name) VALUES (:id, 'Existing')"),
            {"id": organization_id},
        )
        await connection.execute(
            text("INSERT INTO agents (id, organization_id) VALUES (:id, :org)"),
            {"id": agent_id, "org": organization_id},
        )

    await run_alembic(engine, "upgrade", "head")
    assert await _transport_column(engine) == "NO"
    async with engine.connect() as connection:
        transport = await connection.scalar(
            text("SELECT transport FROM agents WHERE id = :id"), {"id": agent_id}
        )
    assert transport == "prisma_client"
