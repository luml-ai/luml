from datetime import datetime
from enum import StrEnum
from typing import Any
from uuid import UUID

from pydantic import AliasPath, BaseModel, Field, field_validator, model_validator

from luml.schemas.artifacts import ArtifactType
from luml.schemas.base import BaseOrmConfig
from luml.schemas.track_base import TrackBase


class TrackSortBy(StrEnum):
    NAME = "name"
    DESCRIPTION = "description"
    TOTAL_ENTRIES = "total_entries"
    CREATED_AT = "created_at"


class TrackEntrySortBy(StrEnum):
    ARTIFACT_NAME = "artifact_name"
    DESCRIPTION = "description"
    STAGE = "stage"
    VERSION = "version"
    CREATED_AT = "created_at"


class StageCreateIn(BaseModel):
    name: str


class StageCreate(StageCreateIn):
    track_id: UUID


class Stage(BaseModel, BaseOrmConfig):
    created_by_agent: str | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    id: UUID
    track_id: UUID
    name: str
    is_used: bool = False
    created_at: datetime
    updated_at: datetime | None = None


class StageUpdateIn(BaseModel):
    name: str | None = None


class StageUpsertIn(BaseModel):
    id: UUID | None = None
    name: str


class StageUpdate(StageUpdateIn):
    id: UUID | None = None


class TrackCreateIn(BaseModel):
    name: str
    artifact_type: ArtifactType
    description: str | None = None
    tags: list[str] | None = None
    stages: list[str] = Field(default_factory=list)


class TrackCreate(TrackCreateIn):
    orbit_id: UUID


class Track(TrackBase):
    created_by_agent: str | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    orbit_id: UUID | None
    organization_id: UUID | None = None
    artifact_type: str
    description: str | None = None
    tags: list[str] | None = None
    stages: list[Stage] = Field(default_factory=list)
    next_version: int
    total_entries: int


class TrackUpdateIn(BaseModel):
    name: str | None = None
    description: str | None = None
    tags: list[str] | None = None
    stages: list[StageUpsertIn] | None = None
    expected_stage_ids: list[UUID] | None = None

    @field_validator("name", mode="before")
    @classmethod
    def reject_null_name(cls, value: Any) -> Any:  # noqa: ANN401
        if value is None:
            raise ValueError("name cannot be null; omit it instead")
        return value

    @model_validator(mode="after")
    def check_expected_stage_ids(self) -> TrackUpdateIn:
        if self.expected_stage_ids is not None and self.stages is None:
            raise ValueError("expected_stage_ids requires stages")
        return self


class TrackUpdate(TrackUpdateIn):
    id: UUID | None = None


class TrackEntryCreate(BaseModel):
    track_id: UUID
    artifact_id: UUID
    added_by: str
    stage_id: UUID | None = None


class TrackEntryCreateIn(BaseModel):
    artifact_id: UUID
    stage_id: UUID | None = None


class TrackEntriesDeleteIn(BaseModel):
    entry_ids: list[UUID] = Field(min_length=1)


class TrackEntry(BaseModel, BaseOrmConfig):
    id: UUID
    track_id: UUID
    artifact_id: UUID
    version: int
    stage_id: UUID | None = None
    added_by: str
    created_at: datetime
    updated_at: datetime | None = None
    artifact_collection_id: UUID | None = Field(
        default=None, validation_alias=AliasPath("artifact", "collection_id")
    )
    artifact_name: str | None = Field(
        default=None, validation_alias=AliasPath("artifact", "name")
    )
    artifact_description: str | None = Field(
        default=None, validation_alias=AliasPath("artifact", "description")
    )
    stage_name: str | None = Field(
        default=None, validation_alias=AliasPath("stage", "name")
    )


class TrackEntryUpdateIn(BaseModel):
    stage_id: UUID | None = None


class TrackEntryUpdate(TrackEntryUpdateIn):
    id: UUID | None = None


class TrackEntriesList(BaseModel):
    items: list[TrackEntry]
    cursor: str | None = None


class TracksList(BaseModel):
    items: list[Track]
    cursor: str | None = None
