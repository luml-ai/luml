from uuid import UUID, uuid4

import pytest
from luml.models import AgentOrm, BeltOrm, ChartedChunkOrm
from sqlalchemy import insert, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.support.alembic import run_alembic
from tests.support.seeds import OrbitFixtureData

SESSION_ID = "migration-session"


async def _seed_pre_existing_rows(data: OrbitFixtureData) -> tuple[UUID, UUID]:
    flow_id, track_id = uuid4(), uuid4()
    params = {
        "orbit": data.orbit.id,
        "user": data.user.id,
        "session": SESSION_ID,
        "flow": flow_id,
        "track": track_id,
    }
    async with data.engine.begin() as connection:
        for statement in (
            "INSERT INTO live_sessions (id, orbit_id, user_id, visibility, started_at) "
            "VALUES (:session, :orbit, :user, 'private', now())",
            "INSERT INTO flows (id, orbit_id, user_id, name, session_id) "
            "VALUES (:flow, :orbit, :user, 'flow', :session)",
            "INSERT INTO tracks (id, orbit_id, name, artifact_type, next_version) "
            "VALUES (:track, :orbit, 'track', 'model', 1)",
        ):
            await connection.execute(text(statement), params)
    return flow_id, track_id


async def _columns(engine: AsyncEngine, table: str) -> dict[str, bool]:
    async with engine.connect() as connection:
        rows = await connection.execute(
            text(
                "SELECT column_name, is_nullable = 'YES' "
                "FROM information_schema.columns "
                "WHERE table_schema = 'public' AND table_name = :table"
            ),
            {"table": table},
        )
        return dict(rows.tuples().all())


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


async def _agent_id(engine: AsyncEngine, organization_id: UUID) -> UUID:
    agent_id = uuid4()
    async with engine.begin() as connection:
        await connection.execute(
            insert(AgentOrm).values(
                id=agent_id, organization_id=organization_id, api_key_hash="key"
            )
        )
    return agent_id


class TestAgentsAndBeltsMigration:
    async def test_upgrade_and_downgrade_keep_pre_existing_rows(
        self, seeded_orbit: OrbitFixtureData
    ) -> None:
        engine = seeded_orbit.engine
        organization_id = seeded_orbit.organization.id
        await run_alembic(engine, "downgrade", "050")
        assert not {"agents", "belts"} & await _tables(engine)
        flow_id, track_id = await _seed_pre_existing_rows(seeded_orbit)

        await run_alembic(engine, "upgrade", "051")
        flow_columns = await _columns(engine, "flows")
        assert flow_columns["user_id"]
        assert flow_columns["agent_id"]
        assert (await _columns(engine, "artifacts"))["collection_id"]
        async with engine.connect() as connection:
            overrides = await connection.scalar(
                text(
                    "SELECT registered_limit_overrides FROM organizations "
                    "WHERE id = :id"
                ),
                {"id": organization_id},
            )
            flow = (
                await connection.execute(
                    text("SELECT user_id, agent_id FROM flows WHERE id = :id"),
                    {"id": flow_id},
                )
            ).one()
            track = (
                await connection.execute(
                    text(
                        "SELECT orbit_id, organization_id, agent_id FROM tracks "
                        "WHERE id = :id"
                    ),
                    {"id": track_id},
                )
            ).one()
        assert overrides == {}
        assert tuple(flow) == (seeded_orbit.user.id, None)
        assert tuple(track) == (seeded_orbit.orbit.id, None, None)

        async with engine.begin() as connection:
            await connection.execute(
                text(
                    "INSERT INTO tracks "
                    "(id, organization_id, name, artifact_type, next_version) "
                    "VALUES (:id, :organization, 'skill', 'skill', 1)"
                ),
                {"id": uuid4(), "organization": organization_id},
            )

        await run_alembic(engine, "downgrade", "050")
        assert not {"agents", "agent_messages", "belts"} & await _tables(engine)
        flow_columns = await _columns(engine, "flows")
        assert "agent_id" not in flow_columns
        assert not flow_columns["user_id"]
        assert not (await _columns(engine, "artifacts"))["collection_id"]
        assert "registered_limit_overrides" not in await _columns(
            engine, "organizations"
        )
        async with engine.connect() as connection:
            assert await connection.scalar(text("SELECT count(*) FROM flows")) == 1
            assert list(await connection.scalars(text("SELECT id FROM tracks"))) == [
                track_id
            ]

    async def test_handed_out_message_reports_its_status_when_deleted(
        self, seeded_orbit: OrbitFixtureData
    ) -> None:
        engine = seeded_orbit.engine
        agent_id = await _agent_id(engine, seeded_orbit.organization.id)
        reported = {}
        for status in ("failed", None):
            message_id = uuid4()
            async with engine.begin() as connection:
                await connection.execute(
                    text(
                        "INSERT INTO agent_messages "
                        "(id, agent_id, package, type, content, expires_at, status) "
                        "VALUES (:id, :agent, 'luml', 'update', '{}', now(), :status)"
                    ),
                    {"id": message_id, "agent": agent_id, "status": status},
                )
                await connection.execute(
                    text("DELETE FROM agent_messages WHERE id = :id"),
                    {"id": message_id},
                )
                reported[status] = await connection.scalar(
                    text("SELECT status FROM agent_message_outcomes WHERE id = :id"),
                    {"id": message_id},
                )
        assert reported == {"failed": "failed", None: "not delivered"}

    async def test_agent_level_is_checked(self, seeded_orbit: OrbitFixtureData) -> None:
        with pytest.raises(IntegrityError, match="agents_level"):
            async with seeded_orbit.engine.begin() as connection:
                await connection.execute(
                    text(
                        "INSERT INTO agents (id, organization_id, level) "
                        "VALUES (:id, :organization, 'team')"
                    ),
                    {"id": uuid4(), "organization": seeded_orbit.organization.id},
                )

    async def test_belt_chunk_numbers_are_checked_and_block_downgrade(
        self, seeded_orbit: OrbitFixtureData
    ) -> None:
        engine = seeded_orbit.engine
        async with engine.begin() as connection:
            uncharted = await connection.scalar(
                insert(BeltOrm)
                .values(
                    orbit_id=seeded_orbit.orbit.id,
                    kind="uncharted",
                    bucket_location="outer",
                )
                .returning(BeltOrm.id)
            )
        with pytest.raises(IntegrityError, match="belts_highest_chunk_number"):
            async with engine.begin() as connection:
                await connection.execute(
                    update(BeltOrm)
                    .where(BeltOrm.id == uncharted)
                    .values(highest_chunk_number=0)
                )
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
            await run_alembic(engine, "downgrade", "050")
        async with engine.connect() as connection:
            assert (
                await connection.scalar(
                    select(BeltOrm.highest_chunk_number).where(
                        BeltOrm.kind == "counted"
                    )
                )
                == 0
            )

    async def test_charted_chunks_are_complete_and_block_downgrade(
        self, seeded_orbit: OrbitFixtureData
    ) -> None:
        engine = seeded_orbit.engine
        async with engine.begin() as connection:
            belt_id = await connection.scalar(
                insert(BeltOrm)
                .values(
                    orbit_id=seeded_orbit.orbit.id,
                    kind="charted",
                    bucket_location="outer",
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
            await run_alembic(engine, "downgrade", "050")
        async with engine.connect() as connection:
            assert await connection.scalar(select(ChartedChunkOrm.name)) == "part"
