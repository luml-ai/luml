from enum import StrEnum
from typing import Annotated, Literal

from pydantic import AliasPath, BaseModel, Field

from lumlflow.schemas.base import BaseOrmConfig


class Organization(BaseModel):
    id: str
    name: str
    logo: str | None = None
    created_at: str
    updated_at: str | None = None


class Orbit(BaseModel):
    id: str
    name: str
    organization_id: str
    bucket_secret_id: str
    total_members: int | None = None
    total_collections: int | None = None
    created_at: str
    updated_at: str | None = None


class Collection(BaseModel):
    id: str
    orbit_id: str
    description: str
    name: str
    type: str
    tags: list[str] | None = None
    total_artifacts: int = 0
    created_at: str
    updated_at: str | None = None


class PaginatedCollections(BaseModel, BaseOrmConfig):
    items: list[Collection]
    cursor: str | None = None


class UploadType(StrEnum):
    AUTO = "auto"
    MODEL = "model"
    EXPERIMENT = "experiment"


class ArtifactIn(BaseModel):
    name: str | None = None
    description: str | None = None
    tags: list[str] | None = None


class RemoteSnapshot(BaseModel):
    artifact_id: str
    type: Literal["model", "experiment"]
    experiment_id: str = Field(validation_alias=AliasPath("origin", "id"))
    rerun_of: str | None = Field(None, validation_alias=AliasPath("origin", "rerun_of"))
    model_id: str | None = Field(None, validation_alias=AliasPath("origin", "model_id"))


class UploadPreviewItem(BaseModel):
    name: str
    size: int
    kinds: list[Literal["experiment", "model"]]
    uploaded: bool = False


class UploadPreview(BaseModel):
    items: list[UploadPreviewItem]
    missing: str | None = None


class UploadArtifactForm(BaseModel):
    include_ancestors: bool = False
    upload_type: UploadType
    embed_experiment: bool = False
    experiment_id: str

    organization_id: str
    orbit_id: str
    collection_id: str

    artifact: ArtifactIn


class UploadFileForm(BaseModel):
    """Manual upload of an arbitrary artifact file from disk.

    Unlike `UploadArtifactForm`, the payload is a user-chosen path
    rather than something derived from a tracked experiment.
    """

    file_path: str

    organization_id: str
    orbit_id: str
    collection_id: str

    artifact: ArtifactIn


class UploadModelForm(BaseModel):
    """Upload of one specific linked model (rather than all of them).

    `experiment_id` scopes the model lookup and provides the experiment
    to embed when `embed_experiment` is set.
    """

    include_ancestors: bool = False
    model_id: str
    experiment_id: str
    embed_experiment: bool = False

    organization_id: str
    orbit_id: str
    collection_id: str

    artifact: ArtifactIn


class Artifact(BaseModel):
    id: str
    collection_id: str
    file_name: str
    name: str
    description: str | None = None
    extra_values: dict
    manifest: dict
    file_hash: str
    file_index: dict[str, tuple[int, int]]
    bucket_location: str
    size: int
    unique_identifier: str
    tags: list[str] | None = None
    status: str
    type: str
    created_at: str
    updated_at: str | None = None


class JobResponse(BaseModel):
    job_id: str


class ProgressEvent(BaseModel):
    type: Literal["progress"] = "progress"
    percent: int


class CompleteEvent(BaseModel):
    type: Literal["complete"] = "complete"
    artifacts: list[Artifact]


class ErrorEvent(BaseModel):
    type: Literal["error"] = "error"
    message: str


class NotFoundEvent(BaseModel):
    type: Literal["not_found"] = "not_found"


ArtifactUploadEvent = Annotated[
    ProgressEvent | CompleteEvent | ErrorEvent | NotFoundEvent,
    Field(discriminator="type"),
]
