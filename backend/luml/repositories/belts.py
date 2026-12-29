from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from uuid import UUID, uuid7

from fastapi import status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import raiseload

from luml.infra.exceptions import (
    ApplicationError,
    BucketSecretNotFoundError,
    ChunkNameTakenError,
    NotFoundError,
    OrbitNotFoundError,
)
from luml.models import BeltOrm, BucketSecretOrm, ChartedChunkOrm, OrbitOrm
from luml.repositories.base import RepositoryBase
from luml.repositories.limits import BELTS_LIMIT, reserve_registered_organization_slot
from luml.schemas.belts import (
    BELT_DELETING,
    MAX_CHUNK_NUMBER,
    Belt,
    BeltKind,
    ChartedChunk,
    belt_location,
)
from luml.schemas.bucket_secrets import BucketSecret


async def _lock_orbit(session: AsyncSession, orbit_id: UUID) -> UUID:
    # A descendant must not be inserted while we collect indexes for deletion.
    organization_id = await session.scalar(
        select(OrbitOrm.organization_id)
        .where(OrbitOrm.id == orbit_id)
        .with_for_update()
    )
    if organization_id is None:
        raise OrbitNotFoundError()
    return organization_id


async def _get_belt(
    session: AsyncSession, orbit_id: UUID, belt_id: UUID, *, read_only: bool = False
) -> BeltOrm:
    belt = await session.scalar(
        select(BeltOrm)
        .where(BeltOrm.id == belt_id, BeltOrm.orbit_id == orbit_id)
        .with_for_update(read=read_only)
    )
    if belt is None:
        raise NotFoundError("Belt not found")
    return belt


async def _pending_chunk(
    session: AsyncSession, orbit_id: UUID, belt_id: UUID, name: str
) -> ChartedChunkOrm:
    belt = await _get_belt(session, orbit_id, belt_id)
    belt.to_belt().check_upload_allowed(BeltKind.CHARTED)
    chunk = await session.get(ChartedChunkOrm, (belt_id, name))
    if chunk is None:
        raise NotFoundError(f"Chunk '{name}' is not registered")
    if chunk.size is not None:
        raise ChunkNameTakenError(name, confirmed=True)
    return chunk


class BeltRepository(RepositoryBase):
    @asynccontextmanager
    async def transaction(self) -> AsyncGenerator[AsyncSession]:
        async with self._get_session() as session, session.begin():
            yield session

    async def get_bucket_secret(
        self, session: AsyncSession, orbit_id: UUID
    ) -> BucketSecret:
        bucket = await session.scalar(
            select(BucketSecretOrm)
            .join(OrbitOrm, OrbitOrm.bucket_secret_id == BucketSecretOrm.id)
            .where(
                OrbitOrm.id == orbit_id,
                OrbitOrm.organization_id == BucketSecretOrm.organization_id,
            )
            .options(raiseload("*"))
            .execution_options(autoflush=False)
        )
        if bucket is None:
            raise BucketSecretNotFoundError()
        return bucket.to_bucket_secret()

    async def create_belt(
        self,
        session: AsyncSession,
        orbit_id: UUID,
        parent_id: UUID | None = None,
        *,
        kind: BeltKind = BeltKind.UNCHARTED,
    ) -> BeltOrm:
        organization_id = await _lock_orbit(session, orbit_id)
        parent_location = None
        if parent_id is not None:
            parent = await _get_belt(session, orbit_id, parent_id)
            if parent.deleting_at is not None:
                raise ApplicationError(BELT_DELETING, status.HTTP_409_CONFLICT)
            parent_location = parent.bucket_location
        await reserve_registered_organization_slot(
            session, organization_id, BELTS_LIMIT
        )
        belt_id = uuid7()
        belt = BeltOrm(
            id=belt_id,
            orbit_id=orbit_id,
            parent_id=parent_id,
            kind=kind,
            bucket_location=belt_location(
                organization_id, orbit_id, belt_id, parent_location
            ),
        )
        session.add(belt)
        return belt

    async def get_belt(
        self, session: AsyncSession, orbit_id: UUID, belt_id: UUID
    ) -> Belt:
        # Signing calls may overlap, but locking or deleting must wait for them.
        belt = await _get_belt(session, orbit_id, belt_id, read_only=True)
        return belt.to_belt()

    async def allocate_chunk_numbers(
        self, session: AsyncSession, orbit_id: UUID, belt_id: UUID, count: int
    ) -> tuple[Belt, range]:
        row = await _get_belt(session, orbit_id, belt_id)
        row.to_belt().check_upload_allowed(BeltKind.COUNTED)
        highest = row.highest_chunk_number
        start = 0 if highest is None else highest + 1
        numbers = range(start, start + count)
        if numbers[-1] > MAX_CHUNK_NUMBER:
            raise ApplicationError(
                "Not enough chunk numbers left in this belt", status.HTTP_409_CONFLICT
            )
        row.highest_chunk_number = numbers[-1]
        return row.to_belt(), numbers

    async def register_charted_chunks(
        self,
        session: AsyncSession,
        orbit_id: UUID,
        belt_id: UUID,
        names: tuple[str, ...],
        *,
        take_over: bool,
    ) -> Belt:
        # All chunk mutations and the lock check serialize on the same belt row.
        belt = (await _get_belt(session, orbit_id, belt_id)).to_belt()
        belt.check_upload_allowed(BeltKind.CHARTED)
        rows = await session.execute(
            select(ChartedChunkOrm.name, ChartedChunkOrm.size).where(
                ChartedChunkOrm.belt_id == belt_id, ChartedChunkOrm.name.in_(names)
            )
        )
        confirmed_by_name = {name: size is not None for name, size in rows}
        new_chunks: list[ChartedChunkOrm] = []
        for name in names:
            if name not in confirmed_by_name:
                new_chunks.append(ChartedChunkOrm(belt_id=belt_id, name=name))
            elif confirmed_by_name[name] or not take_over:
                raise ChunkNameTakenError(name, confirmed=confirmed_by_name[name])

        if new_chunks:
            organization = await session.execute(
                select(OrbitOrm.organization_id).where(OrbitOrm.id == orbit_id)
            )
            await reserve_registered_organization_slot(
                session, organization.scalar_one(), BELTS_LIMIT, count=len(new_chunks)
            )
            session.add_all(new_chunks)
        return belt

    async def confirm_charted_chunk(
        self, orbit_id: UUID, belt_id: UUID, chunk: ChartedChunk
    ) -> None:
        async with self.transaction() as session:
            row = await _pending_chunk(session, orbit_id, belt_id, chunk.name)
            row.size = chunk.size
            row.checksum = chunk.checksum

    async def withdraw_charted_chunk(
        self, orbit_id: UUID, belt_id: UUID, name: str
    ) -> None:
        async with self.transaction() as session:
            row = await _pending_chunk(session, orbit_id, belt_id, name)
            await session.delete(row)

    async def get_charted_chunks(
        self,
        session: AsyncSession,
        orbit_id: UUID,
        belt_id: UUID,
        names: tuple[str, ...] | None = None,
    ) -> tuple[Belt, list[ChartedChunk]]:
        belt = await self.get_belt(session, orbit_id, belt_id)
        belt.require_kind(BeltKind.CHARTED)
        query = select(ChartedChunkOrm).where(
            ChartedChunkOrm.belt_id == belt_id, ChartedChunkOrm.size.is_not(None)
        )
        if names is not None:
            query = query.where(ChartedChunkOrm.name.in_(names))
        rows = await session.scalars(query.order_by(ChartedChunkOrm.name))
        chunks = [ChartedChunk.model_validate(row) for row in rows]
        if names is not None and len(chunks) != len(names):
            raise NotFoundError("One or more chunks are missing or unconfirmed")
        return belt, chunks

    async def set_locked(self, orbit_id: UUID, belt_id: UUID, *, locked: bool) -> Belt:
        async with self.transaction() as session:
            belt = await _get_belt(session, orbit_id, belt_id)
            if belt.deleting_at is not None:
                raise ApplicationError(BELT_DELETING, status.HTTP_409_CONFLICT)
            if locked and belt.kind == BeltKind.CHARTED:
                pending = select(ChartedChunkOrm.name).where(
                    ChartedChunkOrm.belt_id == belt_id, ChartedChunkOrm.size.is_(None)
                )
                if await session.scalar(select(pending.exists())):
                    raise ApplicationError(
                        "The belt has unconfirmed chunks", status.HTTP_409_CONFLICT
                    )
            belt.locked_at = datetime.now(UTC) if locked else None
            return belt.to_belt()

    async def request_deletion(
        self, session: AsyncSession, orbit_id: UUID, belt_id: UUID
    ) -> list[Belt]:
        await _lock_orbit(session, orbit_id)
        root = await _get_belt(session, orbit_id, belt_id)
        descendants = await session.scalars(
            select(BeltOrm)
            .where(
                BeltOrm.orbit_id == orbit_id,
                BeltOrm.bucket_location.startswith(f"{root.bucket_location}/"),
            )
            .order_by(BeltOrm.bucket_location)
            .with_for_update()
        )
        belts = [root, *descendants]
        requested_at = datetime.now(UTC)
        for belt in belts:
            if belt.deleting_at is None:
                belt.deleting_at = requested_at
        return [belt.to_belt() for belt in belts]

    async def delete_belt(self, orbit_id: UUID, belt_id: UUID) -> None:
        async with self.transaction() as session:
            belt = await _get_belt(session, orbit_id, belt_id)
            if belt.deleting_at is None:
                raise ApplicationError(
                    "Ask for the belt's delete URLs before confirming",
                    status.HTTP_409_CONFLICT,
                )
            await session.delete(belt)
