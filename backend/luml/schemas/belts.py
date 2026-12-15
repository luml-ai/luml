import re
from collections.abc import Sequence
from datetime import datetime
from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel

from luml.infra.exceptions import ApplicationError
from luml.schemas.base import BaseOrmConfig

BELT_FOLDER_PREFIX = "belt-"
CHUNKS_FOLDER = "chunks"
INDEX_OBJECT = "index"
MAX_CHUNKS_PER_CALL = 1000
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
    bucket_location: str
    locked_at: datetime | None
    deleting_at: datetime | None
    created_at: datetime

    @property
    def index_location(self) -> str:
        return f"{self.bucket_location}/{INDEX_OBJECT}"

    def chunk_location(self, name: str) -> str:
        key = f"{self.bucket_location}/{CHUNKS_FOLDER}/{name}"
        if len(key) > MAX_OBJECT_KEY_LENGTH:
            raise ApplicationError("Chunk name is too long for this belt")
        return key


class CreatedBelt(BaseModel):
    belt: Belt
    index_url: str


class BeltChunkURL(BaseModel):
    name: str
    url: str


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


def check_chunk_names(names: Sequence[str]) -> tuple[str, ...]:
    """Keep the validated names stable across awaits before signing."""
    if isinstance(names, str | bytes) or not isinstance(names, Sequence):
        raise ApplicationError("Provide a sequence of chunk names")
    if not names:
        raise ApplicationError("Name at least one chunk")
    if len(names) > MAX_CHUNKS_PER_CALL:
        raise ApplicationError(f"A call asks for at most {MAX_CHUNKS_PER_CALL} chunks")
    names = tuple(names)
    for name in names:
        if not isinstance(name, str) or not CHUNK_NAME.fullmatch(name):
            raise ApplicationError(
                "Use up to 255 letters, digits, dots, hyphens or underscores for "
                "each chunk name, starting with a letter or digit"
            )
    if len(set(names)) != len(names):
        raise ApplicationError("Each chunk name may be listed once")
    return names
