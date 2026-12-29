from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from luml.constants import MAX_FILE_SIZE_BYTES
from luml.schemas.storage import PartDetails

type BackupSchedule = Literal["daily", "weekly"]
type MemoryErrorState = Literal["backup_failed", "bucket_unavailable", "restore_failed"]


class BackupSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schedule: BackupSchedule | None


class CheckpointReceipt(BaseModel):
    model_config = ConfigDict(extra="forbid")
    size: Annotated[int, Field(strict=True, gt=0, le=MAX_FILE_SIZE_BYTES)]
    sha256: Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]


class CheckpointUpload(CheckpointReceipt):
    upload_id: str | None = Field(default=None, pattern=r"^\S+$", max_length=1024)


class RestoreReceipt(CheckpointReceipt):
    # Existing checkpoints predate the artifact upload limit.
    size: Annotated[int, Field(strict=True, gt=0, le=2**63 - 1)]


class MemoryCheckpoint(BaseModel):
    id: UUID
    taken_at: datetime
    size: int
    harness: str
    possibly_incompatible: bool


class AgentMemory(BackupSettings):
    bucket: str | None
    checkpoints: list[MemoryCheckpoint]
    error: MemoryErrorState | None
    pending: bool


class RestoreCheckpoint(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirmed_harness: str | None = None


class MemoryTransfer(BaseModel):
    url: str | None = None
    multipart: bool = False
    parts: list[PartDetails] | None = None
    complete_url: str | None = None
    azure: bool
    receipt: RestoreReceipt | None = None
