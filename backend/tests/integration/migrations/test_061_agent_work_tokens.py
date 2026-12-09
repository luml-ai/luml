from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.support.alembic import run_alembic

TOKEN_COLUMNS = {"token_hash", "token_key_hash"}


async def _work_columns(engine: AsyncEngine) -> set[str]:
    async with engine.connect() as connection:
        return set(
            await connection.scalars(
                text(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_name = 'agent_work'"
                )
            )
        )


async def _token_hash_is_unique(engine: AsyncEngine) -> bool:
    async with engine.connect() as connection:
        return bool(
            await connection.scalar(
                text(
                    "SELECT EXISTS (SELECT FROM pg_constraint "
                    "WHERE conname = 'agent_work_token_hash_key' AND contype = 'u')"
                )
            )
        )


async def test_work_token_columns_upgrade_and_downgrade(engine: AsyncEngine) -> None:
    assert TOKEN_COLUMNS.issubset(await _work_columns(engine))
    assert await _token_hash_is_unique(engine)

    await run_alembic(engine, "downgrade", "060")
    assert TOKEN_COLUMNS.isdisjoint(await _work_columns(engine))
    assert not await _token_hash_is_unique(engine)

    await run_alembic(engine, "upgrade", "head")
    assert TOKEN_COLUMNS.issubset(await _work_columns(engine))
    assert await _token_hash_is_unique(engine)
