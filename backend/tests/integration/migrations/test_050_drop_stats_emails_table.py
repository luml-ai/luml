from sqlalchemy import inspect
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.support.alembic import run_alembic


def _has_stats_emails(connection: Connection) -> bool:
    return inspect(connection).has_table("stats_emails")


class TestDropStatsEmailsTableMigration:
    async def test_upgrade_drops_and_downgrade_restores_stats_emails(
        self, engine: AsyncEngine
    ) -> None:
        for upgrade in (False, True):
            await run_alembic(
                engine,
                "upgrade" if upgrade else "downgrade",
                "head" if upgrade else "049",
            )
            async with engine.connect() as connection:
                exists = await connection.run_sync(_has_stats_emails)
            assert exists is not upgrade
