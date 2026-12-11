from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.support.alembic import run_alembic


async def _tables(engine: AsyncEngine) -> set[str]:
    async with engine.connect() as connection:
        return set(
            await connection.scalars(
                text(
                    "SELECT table_name FROM information_schema.tables "
                    "WHERE table_schema = 'public'"
                )
            )
        )


async def test_agent_secrets_schema_upgrades_and_downgrades(
    engine: AsyncEngine,
) -> None:
    secret_tables = {"agent_secrets", "agent_secret_grants"}
    assert secret_tables <= await _tables(engine)

    await run_alembic(engine, "downgrade", "063")
    assert not secret_tables & await _tables(engine)

    await run_alembic(engine, "upgrade", "head")
    assert secret_tables <= await _tables(engine)
