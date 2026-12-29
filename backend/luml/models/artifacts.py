import uuid
from typing import TYPE_CHECKING, Any

from sqlalchemy import UUID, BigInteger, Exists, ForeignKey, Index, String, func, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import (
    Mapped,
    column_property,
    mapped_column,
    relationship,
)

from luml.models.base import Base, TimestampMixin
from luml.schemas.artifacts import (
    WEIGHTS_SUMMARY_PATTERN,
    Artifact,
    ArtifactDetails,
    ArtifactListed,
    ArtifactStatus,
    ArtifactType,
)

# v1 snapshots store a zipped exp.db.zip; v2 store a raw exp.db that browsers
# read by HTTP Range. Mirrors FnnxService.findExperimentSnapshotArchiveName.
EXPERIMENT_SNAPSHOT_PATTERN = (
    r"meta_artifacts/dataforce\.studio~c~~c~"
    r"experiment_snapshot~c~v[12]~~et~~[^/]+/exp\.db(\.zip)?$"
    r"|^exp\.db(\.zip)?$"
)


def _has_member(
    file_index: Mapped[dict[str, tuple[int, int]]],
    pattern: str,
) -> Exists:
    keys = func.jsonb_object_keys(file_index).table_valued("key").render_derived()
    return select(1).select_from(keys).where(keys.c.key.op("~")(pattern)).exists()


class ArtifactOrm(TimestampMixin, Base):
    __tablename__ = "artifacts"
    __table_args__ = (
        Index(
            "ix_artifacts_extra_values_gin",
            "extra_values",
            postgresql_using="gin",
        ),
        Index(
            "ix_artifacts_tags_gin",
            "tags",
            postgresql_using="gin",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid7
    )
    # None for a skill of the organization: its track entry holds it.
    collection_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("collections.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    file_name: Mapped[str] = mapped_column(String, nullable=False)
    name: Mapped[str] = mapped_column(String, nullable=False)
    description: Mapped[str | None] = mapped_column(String, nullable=True)
    extra_values: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    experiment_origin: Mapped[dict[str, Any] | None] = mapped_column(
        JSONB(none_as_null=True)
    )
    manifest: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    file_hash: Mapped[str] = mapped_column(String, nullable=False)
    file_index: Mapped[dict[str, tuple[int, int]]] = mapped_column(
        JSONB, nullable=False
    )
    has_experiment_snapshot: Mapped[bool] = column_property(
        _has_member(file_index, EXPERIMENT_SNAPSHOT_PATTERN), deferred=True
    )
    bucket_location: Mapped[str] = mapped_column(String, nullable=False)
    # Work IDs must outlive the work row so closing work never transfers ownership.
    multipart_owner_id: Mapped[uuid.UUID | None]
    multipart_upload_id: Mapped[str | None]
    size: Mapped[int] = mapped_column(BigInteger, nullable=False)
    unique_identifier: Mapped[str] = mapped_column(String, nullable=False)
    tags: Mapped[list[str] | None] = mapped_column(JSONB, nullable=True, default=list)
    created_by_user: Mapped[str | None] = mapped_column(String, nullable=False)
    status: Mapped[str] = mapped_column(
        String,
        nullable=False,
        default=ArtifactStatus.PENDING_UPLOAD.value,
    )
    type: Mapped[str] = mapped_column(String, nullable=False)

    has_weights_summary: Mapped[bool] = column_property(
        (type == ArtifactType.MODEL) & _has_member(file_index, WEIGHTS_SUMMARY_PATTERN),
        deferred=True,
    )

    collection: Mapped[CollectionOrm | None] = relationship(
        "CollectionOrm", back_populates="artifacts", lazy="selectin"
    )
    deployments = relationship("DeploymentOrm", back_populates="artifacts")

    def __repr__(self) -> str:
        return f"Artifact(id={self.id!r}, identifier={self.unique_identifier!r})"

    def to_artifact(self) -> Artifact:
        return Artifact.model_validate(self)

    def to_listed_artifact(self) -> ArtifactListed:
        return ArtifactListed.model_validate(self)

    def to_artifact_details(self) -> ArtifactDetails:
        return ArtifactDetails.model_validate(self)


if TYPE_CHECKING:
    from luml.models.collection import CollectionOrm
