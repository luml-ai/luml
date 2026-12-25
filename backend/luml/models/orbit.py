import uuid
from collections.abc import Sequence
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    UUID,
    DateTime,
    ForeignKey,
    String,
    UniqueConstraint,
    func,
    select,
)
from sqlalchemy.orm import Mapped, column_property, mapped_column, relationship

from luml.models.artifacts import ArtifactOrm
from luml.models.base import Base, TimestampMixin
from luml.models.bucket_secrets import BucketSecretOrm
from luml.models.collection import CollectionOrm
from luml.models.orbit_secret import OrbitSecretOrm
from luml.models.organization import AgentOrm, OrganizationOrm
from luml.models.satellite import SatelliteOrm
from luml.models.tracks import TrackOrm
from luml.models.user import UserOrm
from luml.schemas.orbit import Orbit, OrbitDetails, OrbitMember


class OrbitMembersOrm(TimestampMixin, Base):
    __tablename__ = "orbit_members"
    __table_args__ = (UniqueConstraint("orbit_id", "user_id", name="orbit_member"),)

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid7
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    orbit_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("orbits.id", ondelete="CASCADE"), nullable=False
    )
    role: Mapped[str] = mapped_column(String, nullable=False)
    user: Mapped[UserOrm] = relationship(
        "UserOrm", back_populates="orbit_memberships", lazy="selectin"
    )
    orbit: Mapped[OrbitOrm] = relationship(
        "OrbitOrm", back_populates="members", lazy="selectin"
    )

    def __repr__(self) -> str:
        return f"OrbitMember(id={self.id!r}, user_id={self.user_id!r})"

    def to_orbit_member(self) -> OrbitMember:
        return OrbitMember.model_validate(self)

    @classmethod
    def to_orbit_members_list(
        cls, members: Sequence[OrbitMembersOrm]
    ) -> list[OrbitMember]:
        return [OrbitMember.model_validate(member) for member in members]


class OrbitAgentOrm(Base):
    __tablename__ = "orbit_agents"

    orbit_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("orbits.id", ondelete="CASCADE"), primary_key=True
    )
    agent_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("agents.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    added_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class OrbitOrm(TimestampMixin, Base):
    __tablename__ = "orbits"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid7
    )
    name: Mapped[str] = mapped_column(String, nullable=False)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
    )
    bucket_secret_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("bucket_secrets.id", ondelete="RESTRICT"),
        nullable=False,
    )
    relay_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("relays.id", ondelete="SET NULL"),
        nullable=True,
    )

    members: Mapped[list[OrbitMembersOrm]] = relationship(
        back_populates="orbit", cascade="all, delete, delete-orphan"
    )
    agents: Mapped[list[AgentOrm]] = relationship(
        secondary="orbit_agents",
        viewonly=True,
        order_by=(OrbitAgentOrm.added_at, AgentOrm.id),
    )

    collections: Mapped[list[CollectionOrm]] = relationship(
        back_populates="orbit", cascade="all, delete, delete-orphan"
    )

    tracks: Mapped[list[TrackOrm]] = relationship(
        back_populates="orbit", cascade="all, delete, delete-orphan"
    )

    satellites: Mapped[list[SatelliteOrm]] = relationship(
        back_populates="orbit", cascade="all, delete, delete-orphan"
    )

    deployments: Mapped[list[DeploymentOrm]] = relationship(
        back_populates="orbit", cascade="all, delete, delete-orphan"
    )

    secrets: Mapped[list[OrbitSecretOrm]] = relationship(
        back_populates="orbit", cascade="all, delete, delete-orphan"
    )

    bucket_secret: Mapped[BucketSecretOrm] = relationship(
        "BucketSecretOrm",
        back_populates="orbits",
        lazy="selectin",
    )

    organization: Mapped[OrganizationOrm] = relationship(
        "OrganizationOrm",
        back_populates="orbits",
        lazy="selectin",
    )

    total_members = column_property(
        select(func.count(OrbitMembersOrm.id))
        .where(OrbitMembersOrm.orbit_id == id)
        .correlate_except(OrbitMembersOrm)
        .scalar_subquery()
        + select(func.count(OrbitAgentOrm.agent_id))
        .where(OrbitAgentOrm.orbit_id == id)
        .correlate_except(OrbitAgentOrm)
        .scalar_subquery()
    )

    total_collections = column_property(
        select(func.count(CollectionOrm.id))
        .where(CollectionOrm.orbit_id == id)
        .correlate_except(CollectionOrm)
        .scalar_subquery()
    )

    total_satellites = column_property(
        select(func.count(SatelliteOrm.id))
        .where(SatelliteOrm.orbit_id == id)
        .correlate_except(SatelliteOrm)
        .scalar_subquery()
    )

    total_artifacts = column_property(
        select(func.count(ArtifactOrm.id))
        .join(CollectionOrm, ArtifactOrm.collection_id == CollectionOrm.id)
        .where(CollectionOrm.orbit_id == id)
        .correlate_except(ArtifactOrm, CollectionOrm)
        .scalar_subquery()
    )

    def __repr__(self) -> str:
        return f"Orbit(id={self.id!r})"

    def to_orbit(self) -> Orbit:
        return Orbit.model_validate(self)

    def to_orbit_details(self) -> OrbitDetails:
        return OrbitDetails.model_validate(self)

    @classmethod
    def to_orbits_list(cls, orbits: Sequence[OrbitOrm]) -> list[Orbit]:
        return [Orbit.model_validate(orbit) for orbit in orbits]


if TYPE_CHECKING:
    from luml.models.deployment import DeploymentOrm
