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
    NotFoundError,
    OrbitNotFoundError,
)
from luml.models import BeltOrm, BucketSecretOrm, OrbitOrm
from luml.repositories.base import RepositoryBase
from luml.repositories.limits import BELTS_LIMIT, reserve_registered_organization_slot
from luml.schemas.belts import (
    BELT_DELETING,
    MAX_CHUNK_NUMBER,
    Belt,
    BeltKind,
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

    async def set_locked(self, orbit_id: UUID, belt_id: UUID, *, locked: bool) -> Belt:
        async with self.transaction() as session:
            belt = await _get_belt(session, orbit_id, belt_id)
            if belt.deleting_at is not None:
                raise ApplicationError(BELT_DELETING, status.HTTP_409_CONFLICT)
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
