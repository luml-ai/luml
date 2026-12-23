import re
from collections.abc import Sequence
from datetime import datetime
from enum import StrEnum
from itertools import islice
from uuid import UUID

from fastapi import status
from pydantic import BaseModel

from luml.infra.exceptions import ApplicationError
from luml.schemas.base import BaseOrmConfig

BELT_FOLDER_PREFIX = "belt-"
BELT_DELETING = "The belt is being deleted"
CHUNKS_FOLDER = "chunks"
INDEX_OBJECT = "index"
MAX_CHUNKS_PER_CALL = 1000
MAX_CHUNK_NUMBER = 2**63 - 1
CHUNK_NUMBER_WIDTH = len(str(MAX_CHUNK_NUMBER))
MAX_OBJECT_KEY_LENGTH = 1024
# A single ASCII segment keeps every signed key inside chunks/.
CHUNK_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,254}")


class BeltKind(StrEnum):
    UNCHARTED = "uncharted"
    COUNTED = "counted"
    CHARTED = "charted"


class Belt(BaseModel, BaseOrmConfig):
    id: UUID
    orbit_id: UUID
    parent_id: UUID | None
    kind: BeltKind
    highest_chunk_number: int | None = None
    bucket_location: str
    locked_at: datetime | None
    deleting_at: datetime | None
    created_at: datetime

    @property
    def index_location(self) -> str:
        return f"{self.bucket_location}/{INDEX_OBJECT}"

    def require_kind(self, kind: BeltKind) -> None:
        if self.kind != kind:
            raise ApplicationError(f"Only {kind} belts support this operation")

    def check_upload_allowed(self, kind: BeltKind) -> None:
        self.require_kind(kind)
        if self.deleting_at is not None:
            raise ApplicationError(BELT_DELETING, status.HTTP_409_CONFLICT)
        if self.locked_at is not None:
            raise ApplicationError("The belt is locked", status.HTTP_409_CONFLICT)

    def chunk_location(self, name: str) -> str:
        key = f"{self.bucket_location}/{CHUNKS_FOLDER}/{name}"
        if len(key) > MAX_OBJECT_KEY_LENGTH:
            raise ApplicationError("Chunk name is too long for this belt")
        return key

    def counted_chunk_location(self, number: int) -> str:
        # Fixed width keeps a plain bucket listing in numeric order.
        return self.chunk_location(str(number).zfill(CHUNK_NUMBER_WIDTH))


class CreatedBelt(BaseModel):
    belt: Belt
    index_url: str


class BeltChunkURL(BaseModel):
    name: str
    url: str


class CountedChunkURL(BaseModel):
    number: int
    url: str


class ChartedChunk(BaseModel, BaseOrmConfig):
    name: str
    size: int
    checksum: str


class BeltIndexURL(BaseModel):
    belt_id: UUID
    url: str


def belt_location(
    organization_id: UUID,
    orbit_id: UUID,
    belt_id: UUID,
    parent_location: str | None = None,
) -> str:
    parent = parent_location or f"organization-{organization_id}/orbit-{orbit_id}"
    location = f"{parent}/{BELT_FOLDER_PREFIX}{belt_id}"
    if len(f"{location}/{CHUNKS_FOLDER}/") >= MAX_OBJECT_KEY_LENGTH:
        raise ApplicationError("Belt folders are nested too deeply to store chunks")
    return location


def check_chunk_count(count: int) -> None:
    if type(count) is not int or count < 1:
        raise ApplicationError("Request at least one chunk")
    if count > MAX_CHUNKS_PER_CALL:
        raise ApplicationError(f"A call asks for at most {MAX_CHUNKS_PER_CALL} chunks")


def check_chunk_batch[T](items: Sequence[T]) -> tuple[T, ...]:
    """Keep the validated batch stable across awaits before signing."""
    if not isinstance(items, Sequence) or isinstance(items, str | bytes | bytearray):
        raise ApplicationError("Provide a sequence of chunk names or numbers")
    # A range covering all chunk numbers can overflow len().
    batch = tuple(islice(items, MAX_CHUNKS_PER_CALL + 1))
    check_chunk_count(len(batch))
    return batch


def check_chunk_names(names: Sequence[str]) -> tuple[str, ...]:
    names = check_chunk_batch(names)
    for name in names:
        if not isinstance(name, str) or not CHUNK_NAME.fullmatch(name):
            raise ApplicationError(
                "Use up to 255 letters, digits, dots, hyphens or underscores for "
                "each chunk name, starting with a letter or digit"
            )
    if len(set(names)) != len(names):
        raise ApplicationError("Each chunk name may be listed once")
    return names
