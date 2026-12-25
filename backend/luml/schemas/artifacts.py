import re
from datetime import datetime
from enum import StrEnum
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import (
    AfterValidator,
    AliasPath,
    BaseModel,
    ConfigDict,
    Field,
    computed_field,
    field_validator,
)

from luml.constants import LINEAGE_MAX_BATCH_ITEMS, MAX_FILE_SIZE_BYTES
from luml.schemas.base import BaseOrmConfig
from luml.schemas.collections import Collection
from luml.schemas.deployment import Deployment, DeploymentBase, DeploymentStatus
from luml.schemas.storage import AzureUploadDetails, S3UploadDetails
from luml.schemas.track_base import TrackBase

WEIGHTS_SUMMARY_PATTERN = r"^meta_artifacts/[^/]+/weights_summary\.json$"

ArtifactNamesField = Annotated[
    str,
    Field(
        pattern=r"^[^:\"*\`~#%;'^]+\.[^\s:\"*\`~#%;'^]+$",
        description="Must be in the format '<filename>.<extension>'. "
        "Whitespace is forbidden in the extension."
        "filename mustn't contain characters: \" * ` ~ # % ; ' ^ ",
    ),
]


def _validate_artifact_size(value: int) -> int:
    if value > MAX_FILE_SIZE_BYTES:
        raise ValueError("Artifact cant be bigger than 5TB")
    return value


ArtifactSizeField = Annotated[int, AfterValidator(_validate_artifact_size)]


class ArtifactStatus(StrEnum):
    PENDING_UPLOAD = "pending_upload"
    UPLOADED = "uploaded"
    PENDING_DELETION = "pending_deletion"
    UPLOAD_FAILED = "upload_failed"
    DELETION_FAILED = "deletion_failed"


class ArtifactSortBy(StrEnum):
    CREATED_AT = "created_at"
    NAME = "name"
    SIZE = "size"
    DESCRIPTION = "description"
    STATUS = "status"
    TYPE = "type"


class ArtifactType(StrEnum):
    MODEL = "model"
    EXPERIMENT = "experiment"
    DATASET = "dataset"
    SKILL = "skill"


class ArtifactDeleteReason(StrEnum):
    NOT_FOUND = "not_found"
    DEPLOYMENTS = "deployments"
    TRACKS = "tracks"
    NOT_PENDING_DELETION = "not_pending_deletion"
    STORAGE_ERROR = "storage_error"


class ArtifactsDeleteRequest(BaseModel):
    artifact_ids: Annotated[list[UUID], Field(min_length=1, max_length=100)]

    @field_validator("artifact_ids")
    @classmethod
    def collapse_duplicate_ids(cls, artifact_ids: list[UUID]) -> list[UUID]:
        return list(dict.fromkeys(artifact_ids))


class ArtifactsDeleteConfirmRequest(ArtifactsDeleteRequest):
    force: bool = False


class ArtifactDeleteDeployment(BaseModel):
    id: UUID
    name: str
    status: DeploymentStatus


class ArtifactDeleteTrack(BaseModel):
    id: UUID
    name: str


class ArtifactDeleteFailure(BaseModel):
    artifact_id: UUID
    name: str | None
    reason: ArtifactDeleteReason
    deployments: list[ArtifactDeleteDeployment] = Field(default_factory=list)
    tracks: list[ArtifactDeleteTrack] = Field(default_factory=list)


class ArtifactDeleteURL(BaseModel):
    artifact_id: UUID
    name: str
    url: str


class ArtifactsDeleteURLsResponse(BaseModel):
    urls: list[ArtifactDeleteURL]
    failed: list[ArtifactDeleteFailure]


class ArtifactsDeleteResponse(BaseModel):
    deleted: list[UUID]
    failed: list[ArtifactDeleteFailure]


class ModelIO(BaseModel):
    name: str
    content_type: str
    dtype: str
    tags: list[str] | None = None


class JSON(ModelIO):
    content_type: Literal["JSON"]  # ty: ignore[incompatible-mutable-override]


class NDJSON(ModelIO):
    content_type: Literal["NDJSON"]  # ty: ignore[incompatible-mutable-override]
    dtype: str = Field(
        ...,  # required field
        pattern=r"^(Array\[.+\]|NDContainer\[.+\])$",
        description="Must be in format 'Array[...]' or 'NDContainer[...]'",
    )
    shape: list[str | int]


class Var(BaseModel):
    name: str
    description: str
    tags: list[str] | None = None


class Manifest(BaseModel):
    variant: str

    name: str | None = None
    version: str | None = None
    description: str | None = None

    producer_name: str
    producer_version: str
    producer_tags: list[str]

    inputs: list[NDJSON | JSON]
    outputs: list[NDJSON | JSON]

    dynamic_attributes: list[Var]
    env_vars: list[Var]


class LumlArtifactManifest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    type: str = Field(..., alias="artifact_type")

    variant: str
    name: str | None = None
    description: str | None = None
    version: str | None = None

    producer_name: str
    producer_version: str
    producer_tags: list[str]

    payload: dict[str, Any]


class ArtifactUpdate(BaseModel):
    id: UUID
    name: str | None = None
    description: str | None = None
    status: ArtifactStatus | None = None
    tags: list[str] | None = None


class ArtifactUpdateIn(BaseModel):
    name: str | None = None
    description: str | None = None
    tags: list[str] | None = None
    status: (
        Literal[
            ArtifactStatus.UPLOADED,
            ArtifactStatus.UPLOAD_FAILED,
            ArtifactStatus.DELETION_FAILED,
        ]
        | None
    ) = None


class ExperimentOrigin(BaseModel):
    id: str
    rerun_of: str | None = None
    model_id: str | None = None


class ArtifactIn(BaseModel):
    experiment_origin: ExperimentOrigin | None = None
    file_name: ArtifactNamesField
    name: str | None = None
    description: str | None = None
    extra_values: dict[str, Any]
    manifest: LumlArtifactManifest | Manifest
    file_hash: str
    file_index: dict[str, tuple[int, int]]
    size: ArtifactSizeField
    tags: list[str] | None = None
    type: ArtifactType | None = None


class ArtifactCreateIn(ArtifactIn):
    lineage_inputs: list[UUID] | None = Field(
        default=None, max_length=LINEAGE_MAX_BATCH_ITEMS
    )


class ArtifactCreate(ArtifactIn):
    type: ArtifactType  # ty: ignore[incompatible-mutable-override]
    collection_id: UUID | None
    bucket_location: str
    multipart_owner_id: UUID | None = None
    unique_identifier: str
    status: ArtifactStatus = ArtifactStatus.PENDING_UPLOAD
    created_by_user: str | None = None


class ArtifactBase(BaseModel, BaseOrmConfig):
    file_name: str
    name: str | None = None
    description: str | None = None
    extra_values: dict[str, Any]
    file_hash: str
    size: ArtifactSizeField
    tags: list[str] | None = None
    id: UUID
    type: ArtifactType
    collection_id: UUID | None
    bucket_location: str
    unique_identifier: str
    status: ArtifactStatus
    created_by_user: str | None = None
    created_at: datetime
    updated_at: datetime | None = None

    @property
    def display_name(self) -> str:
        return self.name or self.file_name


class Artifact(ArtifactBase):
    collection_name: str | None = Field(
        default=None, exclude_if=lambda name: name is None
    )
    manifest: LumlArtifactManifest | Manifest
    file_index: dict[str, tuple[int, int]]

    @computed_field
    @property
    def has_weights_summary(self) -> bool:
        return self.type == ArtifactType.MODEL and any(
            re.fullmatch(WEIGHTS_SUMMARY_PATTERN, name) for name in self.file_index
        )


class ArtifactListed(Artifact):
    experiment_origin: ExperimentOrigin | None = None
    deployments: list[DeploymentBase] = []
    collection_name: str = Field(  # ty: ignore[incompatible-mutable-override]
        validation_alias=AliasPath("collection", "name")
    )


class ArtifactListedBase(ArtifactBase):
    deployments: list[DeploymentBase] = []
    collection_name: str = Field(validation_alias=AliasPath("collection", "name"))
    has_experiment_snapshot: bool
    has_weights_summary: bool = False

    @computed_field(json_schema_extra={"deprecated": True})
    @property
    def manifest(self) -> dict[str, Any]:
        return {}

    @computed_field(json_schema_extra={"deprecated": True})
    @property
    def file_index(self) -> dict[str, tuple[int, int]]:
        return {}


class ArtifactDetails(Artifact):
    deployments: list[Deployment] | None = None
    collection: Collection
    tracks: list[TrackBase] = Field(default_factory=list)


class CreateArtifactResponse(BaseModel):
    artifact: Artifact
    upload_details: S3UploadDetails | AzureUploadDetails


class SatelliteArtifactResponse(BaseModel):
    artifact: Artifact
    url: str


class SatelliteModelArtifactResponse(SatelliteArtifactResponse):
    @computed_field(deprecated=True)
    @property
    def model(self) -> Artifact:
        return self.artifact


class ArtifactsList(BaseModel):
    items: list[ArtifactListedBase]
    cursor: str | None
