from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.support.alembic import run_alembic


async def _columns(engine: AsyncEngine) -> set[str]:
    async with engine.connect() as connection:
        return set(
            await connection.scalars(
                text(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_schema = 'public' AND table_name = 'agents'"
                )
            )
        )


async def test_agent_transport_upgrades_and_downgrades(engine: AsyncEngine) -> None:
    assert "transport" in await _columns(engine)

    await run_alembic(engine, "downgrade", "064")
    assert "transport" not in await _columns(engine)

    await run_alembic(engine, "upgrade", "head")
    assert "transport" in await _columns(engine)
