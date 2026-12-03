from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.support.alembic import run_alembic


async def _insert_organization(engine: AsyncEngine) -> UUID:
    async with engine.begin() as connection:
        return await connection.scalar(
            text(
                "INSERT INTO organizations (id, name) "
                "VALUES (gen_random_uuid(), 'limits') RETURNING id"
            )
        )


async def _limits(engine: AsyncEngine, organization_id: UUID) -> tuple[int, ...]:
    async with engine.connect() as connection:
        row = (
            await connection.execute(
                text(
                    "SELECT members_limit, orbits_limit, artifacts_limit, "
                    "satellites_limit FROM organizations WHERE id = :id"
                ),
                {"id": organization_id},
            )
        ).one()
        return tuple(row)


class TestDefaultOrganizationLimitsMigration:
    async def test_new_organizations_get_new_defaults_existing_keep_theirs(
        self, engine: AsyncEngine
    ) -> None:
        await run_alembic(engine, "downgrade", "048")
        existing = await _insert_organization(engine)
        assert await _limits(engine, existing) == (3, 1, 50, 2)

        await run_alembic(engine, "upgrade", "head")
        created = await _insert_organization(engine)

        assert await _limits(engine, existing) == (3, 1, 50, 2)
        assert await _limits(engine, created) == (1, 1, 50, 1)

    async def test_downgrade_restores_old_defaults(self, engine: AsyncEngine) -> None:
        await run_alembic(engine, "downgrade", "048")
        created = await _insert_organization(engine)

        assert await _limits(engine, created) == (3, 1, 50, 2)
