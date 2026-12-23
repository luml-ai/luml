from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.support.alembic import run_alembic


async def _track_columns(engine: AsyncEngine) -> set[str]:
    async with engine.connect() as connection:
        return set(
            await connection.scalars(
                text(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_schema = 'public' AND table_name = 'tracks'"
                )
            )
        )


async def test_own_skills_schema_upgrades_and_downgrades(engine: AsyncEngine) -> None:
    assert "agent_id" in await _track_columns(engine)

    await run_alembic(engine, "downgrade", "062")
    columns = await _track_columns(engine)
    assert "agent_id" not in columns
    assert "organization_id" in columns

    await run_alembic(engine, "upgrade", "head")
    assert "agent_id" in await _track_columns(engine)
