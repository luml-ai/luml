import pytest
from luml.models import BeltOrm, ChartedChunkOrm
from sqlalchemy import insert, select, update
from sqlalchemy.exc import IntegrityError

from tests.support.alembic import run_alembic
from tests.support.seeds import OrbitFixtureData


async def test_charted_chunk_metadata_is_complete_and_survives_failed_downgrade(
    seeded_orbit: OrbitFixtureData,
) -> None:
    engine = seeded_orbit.engine
    async with engine.begin() as connection:
        belt_id = await connection.scalar(
            insert(BeltOrm)
            .values(
                orbit_id=seeded_orbit.orbit.id, kind="charted", bucket_location="outer"
            )
            .returning(BeltOrm.id)
        )
        await connection.execute(
            insert(ChartedChunkOrm).values(belt_id=belt_id, name="part")
        )

    for size, checksum in ((None, "hash"), (1, None), (-1, "hash"), (1, " ")):
        with pytest.raises(IntegrityError, match="charted_chunks_confirmation"):
            async with engine.begin() as connection:
                await connection.execute(
                    update(ChartedChunkOrm).values(size=size, checksum=checksum)
                )
    with pytest.raises(RuntimeError, match="charted chunks"):
        await run_alembic(engine, "downgrade", "067")
    async with engine.connect() as connection:
        assert await connection.scalar(select(ChartedChunkOrm.name)) == "part"
