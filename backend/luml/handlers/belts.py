from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi import status
from sqlalchemy.ext.asyncio import AsyncSession

from luml.clients.base_storage_client import BaseStorageClient
from luml.clients.storage_factory import create_storage_client
from luml.infra.db import engine
from luml.infra.exceptions import ApplicationError, BucketConnectionError
from luml.repositories.belts import BeltRepository
from luml.schemas.belts import (
    INDEX_OBJECT,
    Belt,
    BeltChunkURL,
    BeltIndexURL,
    BeltKind,
    CountedChunkURL,
    CreatedBelt,
    check_chunk_batch,
    check_chunk_count,
    check_chunk_names,
)
from luml.schemas.bucket_secrets import S3BucketSecret

# Locking cannot revoke a URL that has already been signed.
UPLOAD_URL_EXPIRY = timedelta(minutes=15)
# A PUT started just before expiry can finish after it.
INDEX_UPLOAD_GRACE = timedelta(minutes=5)


class BeltHandler:
    """The owning package authorizes access to its belts."""

    __repository: BeltRepository = BeltRepository(engine)

    async def _storage(
        self, session: AsyncSession, orbit_id: UUID
    ) -> BaseStorageClient:
        secret = await self.__repository.get_bucket_secret(session, orbit_id)
        # Without a region MinIO looks it up, and without credentials it returns
        # unsigned URLs.
        if isinstance(secret, S3BucketSecret) and (
            not secret.region.strip() or not secret.access_key or not secret.secret_key
        ):
            raise BucketConnectionError(
                "A region and credentials are required to sign S3 belt URLs"
            )
        return create_storage_client(secret.type)(secret)  # ty: ignore[invalid-argument-type]

    async def create_belt(
        self,
        orbit_id: UUID,
        parent_id: UUID | None = None,
        *,
        kind: BeltKind = BeltKind.UNCHARTED,
    ) -> CreatedBelt:
        """The client must write the index before uploading the first chunk."""
        if kind not in (BeltKind.UNCHARTED, BeltKind.COUNTED):
            raise ApplicationError("Unsupported belt kind")
        async with self.__repository.transaction() as session:
            belt = await self.__repository.create_belt(
                session, orbit_id, parent_id, kind=kind
            )
            storage = await self._storage(session, orbit_id)
            index_url = await storage.get_upload_url(
                f"{belt.bucket_location}/{INDEX_OBJECT}", UPLOAD_URL_EXPIRY
            )
            # The transaction may have waited for locks before signing the index.
            belt.created_at = datetime.now(UTC)
            return CreatedBelt(belt=belt.to_belt(), index_url=index_url)

    async def get_belt(self, orbit_id: UUID, belt_id: UUID) -> Belt:
        async with self.__repository.transaction() as session:
            return await self.__repository.get_belt(session, orbit_id, belt_id)

    async def chunk_upload_urls(
        self, orbit_id: UUID, belt_id: UUID, names: Sequence[str]
    ) -> list[BeltChunkURL]:
        names = check_chunk_names(names)
        async with self.__repository.transaction() as session:
            belt = await self.__repository.get_belt(session, orbit_id, belt_id)
            belt.check_upload_allowed(BeltKind.UNCHARTED)
            storage = await self._storage(session, orbit_id)
            return [
                BeltChunkURL(
                    name=name,
                    url=await storage.get_upload_url(
                        belt.chunk_location(name), UPLOAD_URL_EXPIRY
                    ),
                )
                for name in names
            ]

    async def chunk_download_urls(
        self, orbit_id: UUID, belt_id: UUID, names: Sequence[str]
    ) -> list[BeltChunkURL]:
        names = check_chunk_names(names)
        async with self.__repository.transaction() as session:
            belt = await self.__repository.get_belt(session, orbit_id, belt_id)
            belt.require_kind(BeltKind.UNCHARTED)
            storage = await self._storage(session, orbit_id)
            return [
                BeltChunkURL(
                    name=name,
                    url=await storage.get_download_url(belt.chunk_location(name)),
                )
                for name in names
            ]

    async def counted_chunk_upload_urls(
        self, orbit_id: UUID, belt_id: UUID, count: int
    ) -> list[CountedChunkURL]:
        check_chunk_count(count)
        async with self.__repository.transaction() as session:
            belt, numbers = await self.__repository.allocate_chunk_numbers(
                session, orbit_id, belt_id, count
            )
            storage = await self._storage(session, orbit_id)
            return [
                CountedChunkURL(
                    number=number,
                    url=await storage.get_upload_url(
                        belt.counted_chunk_location(number), UPLOAD_URL_EXPIRY
                    ),
                )
                for number in numbers
            ]

    async def counted_chunk_download_urls(
        self, orbit_id: UUID, belt_id: UUID, numbers: Sequence[int]
    ) -> list[CountedChunkURL]:
        """A missing object is a hole for the reader to skip."""
        numbers = check_chunk_batch(numbers)
        if any(type(number) is not int or number < 0 for number in numbers):
            raise ApplicationError("Chunk numbers must be nonnegative integers")
        if len(set(numbers)) != len(numbers):
            raise ApplicationError("Each chunk number may be listed once")
        async with self.__repository.transaction() as session:
            belt = await self.__repository.get_belt(session, orbit_id, belt_id)
            belt.require_kind(BeltKind.COUNTED)
            highest = belt.highest_chunk_number
            if highest is None or max(numbers) > highest:
                raise ApplicationError("Chunk number has not been handed out")
            storage = await self._storage(session, orbit_id)
            return [
                CountedChunkURL(
                    number=number,
                    url=await storage.get_download_url(
                        belt.counted_chunk_location(number)
                    ),
                )
                for number in numbers
            ]

    async def lock_belt(self, orbit_id: UUID, belt_id: UUID) -> Belt:
        return await self.__repository.set_locked(orbit_id, belt_id, locked=True)

    async def unlock_belt(self, orbit_id: UUID, belt_id: UUID) -> Belt:
        return await self.__repository.set_locked(orbit_id, belt_id, locked=False)

    async def request_delete_urls(
        self, orbit_id: UUID, belt_id: UUID
    ) -> list[BeltIndexURL]:
        """Wait for any outstanding index uploads to finish before using these URLs.

        Delete every returned index before confirming deletion of the root.
        """
        async with self.__repository.transaction() as session:
            belts = await self.__repository.request_deletion(session, orbit_id, belt_id)
            last_signed = max(belt.created_at for belt in belts)
            delete_after = last_signed + UPLOAD_URL_EXPIRY + INDEX_UPLOAD_GRACE
            if datetime.now(UTC) < delete_after:
                raise ApplicationError(
                    "A belt index upload may still be in progress. "
                    f"Retry deletion at {delete_after.isoformat()}",
                    status.HTTP_409_CONFLICT,
                )
            storage = await self._storage(session, orbit_id)
            return [
                BeltIndexURL(
                    belt_id=belt.id,
                    url=await storage.get_delete_url(belt.index_location),
                )
                for belt in belts
            ]

    async def confirm_delete(self, orbit_id: UUID, belt_id: UUID) -> None:
        await self.__repository.delete_belt(orbit_id, belt_id)
