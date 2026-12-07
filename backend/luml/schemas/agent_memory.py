from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

type BackupSchedule = Literal["daily", "weekly"]
type MemoryErrorState = Literal["backup_failed", "bucket_unavailable", "restore_failed"]


class BackupSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schedule: BackupSchedule | None


class CheckpointReceipt(BaseModel):
    model_config = ConfigDict(extra="forbid")
    size: Annotated[int, Field(strict=True, gt=0, le=2**63 - 1)]
    sha256: Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]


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
    parts: list[str] | None = None
    part_size: int | None = None
    azure: bool
    receipt: CheckpointReceipt | None = None
