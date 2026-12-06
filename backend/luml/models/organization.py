import uuid
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from pydantic import EmailStr
from sqlalchemy import (
    JSON,
    UUID,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from luml.models import BucketSecretOrm
from luml.models.base import Base, TimestampMixin
from luml.schemas.agent import AgentCapabilities, AgentStatus
from luml.schemas.organization import (
    Organization,
    OrganizationDetails,
    OrganizationInvite,
    OrganizationInviteSimple,
    OrganizationMember,
    UserInvite,
)


class OrganizationOrm(TimestampMixin, Base):
    __tablename__ = "organizations"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid7
    )
    name: Mapped[str] = mapped_column(String, nullable=False)
    logo: Mapped[str | None] = mapped_column(String, nullable=True)
    members_limit: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default="1"
    )
    orbits_limit: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default="1"
    )
    satellites_limit: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default="1"
    )
    artifacts_limit: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default="50"
    )
    managed_relay_sessions_limit: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default="0"
    )
    own_relay_sessions_limit: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default="5"
    )

    registered_limit_overrides: Mapped[dict[str, int]] = mapped_column(
        JSONB, server_default="{}"
    )

    members: Mapped[list[OrganizationMemberOrm]] = relationship(
        back_populates="organization", cascade="all, delete, delete-orphan"
    )
    invites: Mapped[list[OrganizationInviteOrm]] = relationship(
        back_populates="organization", cascade="all, delete, delete-orphan"
    )
    orbits: Mapped[list[OrbitOrm]] = relationship(
        back_populates="organization", cascade="all, delete, delete-orphan"
    )
    bucket_secrets: Mapped[list[BucketSecretOrm]] = relationship(
        back_populates="organization", cascade="all, delete, delete-orphan"
    )

    def __repr__(self) -> str:
        return f"Organization(id={self.id!r}, name={self.name!r})"

    def to_organization(self) -> Organization:
        return Organization.model_validate(self)

    def to_organization_details(self) -> OrganizationDetails:
        return OrganizationDetails.model_validate(self)


class AgentOrm(TimestampMixin, Base):
    __tablename__ = "agents"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid7)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(100), server_default="Agent")
    role: Mapped[str] = mapped_column(Text, server_default="")
    character: Mapped[str] = mapped_column(String, server_default="orbie")
    color: Mapped[str] = mapped_column(String, server_default="blue")
    bucket_secret_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("bucket_secrets.id", deferrable=True, initially="DEFERRED")
    )
    api_key_hash: Mapped[str | None] = mapped_column(String, unique=True)
    harness: Mapped[str | None] = mapped_column(String)
    llm: Mapped[str | None] = mapped_column(String)
    client_version: Mapped[str | None] = mapped_column(String)
    capabilities: Mapped[AgentCapabilities] = mapped_column(JSON, server_default="{}")
    paired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    retired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    @property
    def status(self) -> AgentStatus:
        if self.retired_at is not None:
            return "retired"
        if self.paired_at is None:
            return "not_paired"
        if self.last_seen_at and datetime.now(UTC) - self.last_seen_at < timedelta(
            minutes=2
        ):
            return "online"
        return "offline"


class OrganizationMemberOrm(TimestampMixin, Base):
    __tablename__ = "organization_members"
    __table_args__ = (
        UniqueConstraint("organization_id", "user_id", name="org_member"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid7
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
    )
    role: Mapped[str] = mapped_column(String, nullable=False)

    user: Mapped[UserOrm] = relationship(
        "UserOrm", back_populates="memberships", lazy="selectin"
    )
    organization: Mapped[OrganizationOrm] = relationship(back_populates="members")

    def __repr__(self) -> str:
        return f"OrganizationMember(id={self.id!r}, user_id={self.user_id!r})"

    def to_organization_member(self) -> OrganizationMember:
        return OrganizationMember.model_validate(self)

    @classmethod
    def to_organization_members(
        cls, members: Sequence[OrganizationMemberOrm]
    ) -> list[OrganizationMember]:
        return [OrganizationMember.model_validate(member) for member in members]


class OrganizationInviteOrm(TimestampMixin, Base):
    __tablename__ = "organization_invites"
    __table_args__ = (
        UniqueConstraint(
            "organization_id",
            "email",
            name="uq_organization_invites_organization_id_email",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=False), primary_key=True, default=uuid.uuid7
    )
    email: Mapped[EmailStr] = mapped_column(String, nullable=False)
    role: Mapped[str] = mapped_column(String, nullable=False)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
    )
    invited_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=False), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )

    organization: Mapped[OrganizationOrm] = relationship(
        back_populates="invites",
        lazy="selectin",
    )
    invited_by_user: Mapped[UserOrm] = relationship("UserOrm", lazy="selectin")

    def __repr__(self) -> str:
        return (
            f"OrganizationInvite(id={self.id!r}, email={self.email!r}, "
            f"role={self.role!r})"
        )

    @classmethod
    def to_invites_list(
        cls, invites: Sequence[OrganizationInviteOrm]
    ) -> list[OrganizationInvite]:
        return [OrganizationInvite.model_validate(invite) for invite in invites]

    @classmethod
    def to_user_invites_list(
        cls, invites: Sequence[OrganizationInviteOrm]
    ) -> list[UserInvite]:
        return [UserInvite.model_validate(invite) for invite in invites]

    def to_organization_invite(self) -> OrganizationInvite:
        return OrganizationInvite.model_validate(self)

    def to_organization_invite_simple(self) -> OrganizationInviteSimple:
        return OrganizationInviteSimple.model_validate(self)


if TYPE_CHECKING:
    from luml.models.orbit import OrbitOrm
    from luml.models.user import UserOrm
