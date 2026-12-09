from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.support.alembic import run_alembic


async def _schema(engine: AsyncEngine) -> tuple[set[str], set[str], bool, bool]:
    async with engine.connect() as connection:
        tables = set(
            await connection.scalars(
                text(
                    "SELECT table_name FROM information_schema.tables "
                    "WHERE table_schema = 'public'"
                )
            )
        )
        columns = set(
            await connection.scalars(
                text(
                    "SELECT table_name || '.' || column_name "
                    "FROM information_schema.columns "
                    "WHERE table_schema = 'public' AND column_name IN "
                    "('skills_bucket_secret_id', 'organization_id')"
                )
            )
        )
        nullable = {
            row[0]: row[1] == "YES"
            for row in await connection.execute(
                text(
                    "SELECT table_name, is_nullable FROM information_schema.columns "
                    "WHERE table_schema = 'public' AND "
                    "((table_name = 'tracks' AND column_name = 'orbit_id') OR "
                    "(table_name = 'artifacts' AND column_name = 'collection_id'))"
                )
            )
        }
        return tables, columns, nullable["tracks"], nullable["artifacts"]


async def test_skills_schema_upgrades_and_downgrades(engine: AsyncEngine) -> None:
    tables, columns, track_orbit_nullable, artifact_collection_nullable = await _schema(
        engine
    )
    assert "agent_skills" in tables
    assert {"organizations.skills_bucket_secret_id", "tracks.organization_id"} <= (
        columns
    )
    assert track_orbit_nullable
    assert artifact_collection_nullable

    await run_alembic(engine, "downgrade", "061")
    tables, columns, track_orbit_nullable, artifact_collection_nullable = await _schema(
        engine
    )
    assert "agent_skills" not in tables
    assert "organizations.skills_bucket_secret_id" not in columns
    assert "tracks.organization_id" not in columns
    assert not track_orbit_nullable
    assert not artifact_collection_nullable

    await run_alembic(engine, "upgrade", "head")
    tables, _, _, _ = await _schema(engine)
    assert "agent_skills" in tables
