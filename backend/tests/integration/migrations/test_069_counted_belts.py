import pytest
from luml.models import BeltOrm
from sqlalchemy import insert, select, update
from sqlalchemy.exc import IntegrityError

from tests.support.alembic import run_alembic
from tests.support.seeds import OrbitFixtureData


async def test_uncharted_belt_survives_downgrade_and_upgrade(
    seeded_orbit: OrbitFixtureData,
) -> None:
    engine = seeded_orbit.engine
    async with engine.begin() as connection:
        belt_id = await connection.scalar(
            insert(BeltOrm)
            .values(
                orbit_id=seeded_orbit.orbit.id,
                kind="uncharted",
                bucket_location="outer",
            )
            .returning(BeltOrm.id)
        )
    await run_alembic(engine, "downgrade", "068")
    await run_alembic(engine, "upgrade", "head")
    async with engine.connect() as connection:
        row = await connection.execute(
            select(BeltOrm.kind, BeltOrm.highest_chunk_number).where(
                BeltOrm.id == belt_id
            )
        )
        assert row.one() == ("uncharted", None)
    with pytest.raises(IntegrityError, match="belts_highest_chunk_number"):
        async with engine.begin() as connection:
            await connection.execute(
                update(BeltOrm)
                .where(BeltOrm.id == belt_id)
                .values(highest_chunk_number=0)
            )


async def test_downgrade_cannot_erase_allocated_chunk_numbers(
    seeded_orbit: OrbitFixtureData,
) -> None:
    engine = seeded_orbit.engine
    async with engine.begin() as connection:
        await connection.execute(
            insert(BeltOrm).values(
                orbit_id=seeded_orbit.orbit.id,
                kind="counted",
                bucket_location="inner",
                highest_chunk_number=0,
            )
        )
    with pytest.raises(RuntimeError, match="chunk numbers"):
        await run_alembic(engine, "downgrade", "068")
    async with engine.connect() as connection:
        assert await connection.scalar(select(BeltOrm.highest_chunk_number)) == 0
