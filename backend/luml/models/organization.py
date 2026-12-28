import uuid
from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from packaging.version import InvalidVersion, Version
from pydantic import EmailStr
from sqlalchemy import (
    JSON,
    UUID,
    CheckConstraint,
    ColumnElement,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    column,
    func,
    select,
    table,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, column_property, mapped_column, relationship

from luml.infra.agent_gateway import pairing_fingerprint
from luml.infra.agent_transports import ONLINE_WINDOW, PRISMA_CLIENT, agent_status
from luml.models import BucketSecretOrm
from luml.models.base import Base, TimestampMixin
from luml.schemas.agent import (
    AgentCapabilities,
    AgentClientUpdate,
    AgentLevel,
    AgentStatus,
)
from luml.schemas.agent_memory import BackupSchedule, MemoryErrorState
from luml.schemas.organization import (
    Organization,
    OrganizationDetails,
    OrganizationInvite,
    OrganizationInviteSimple,
    OrganizationMember,
    UserInvite,
)
from luml.settings import config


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
    skills_bucket_secret_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("bucket_secrets.id", deferrable=True, initially="DEFERRED"),
        nullable=True,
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
        back_populates="organization",
        cascade="all, delete, delete-orphan",
        foreign_keys="BucketSecretOrm.organization_id",
    )

    def __repr__(self) -> str:
        return f"Organization(id={self.id!r}, name={self.name!r})"

    def to_organization(self) -> Organization:
        return Organization.model_validate(self)

    def to_organization_details(self) -> OrganizationDetails:
        return OrganizationDetails.model_validate(self)


# Lightweight tables: OrbitOrm and UserOrm import this module.
_owner_orbits = table("orbits", column("id"), column("name"))
_owner_users = table("users", column("id"), column("full_name"), column("email"))


class AgentOrm(TimestampMixin, Base):
    __tablename__ = "agents"
    __table_args__ = (
        CheckConstraint(
            "level IN ('organization', 'orbit', 'personal')", name="agents_level"
        ),
        CheckConstraint(
            "(level = 'orbit' OR orbit_id IS NULL) "
            "AND (level = 'personal' OR user_id IS NULL)",
            name="agents_level_owner",
        ),
    )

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
    backup_schedule: Mapped[BackupSchedule | None] = mapped_column(
        String, server_default="daily"
    )
    next_backup_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    memory_message_id: Mapped[uuid.UUID | None] = mapped_column()
    memory_error: Mapped[MemoryErrorState | None] = mapped_column(String)
    memory_error_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    update_message_id: Mapped[uuid.UUID | None] = mapped_column()
    update_version: Mapped[str | None] = mapped_column(String)
    update_failure: Mapped[str | None] = mapped_column(String)
    capabilities: Mapped[AgentCapabilities] = mapped_column(JSON, server_default="{}")
    paired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    offline_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    declared_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reconnected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    offline_time: Mapped[timedelta] = mapped_column(server_default="0 seconds")
    retired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    transport: Mapped[str] = mapped_column(
        String, default=PRISMA_CLIENT, server_default=PRISMA_CLIENT
    )
    level: Mapped[AgentLevel] = mapped_column(String, server_default="organization")
    orbit_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("orbits.id", ondelete="SET NULL"), index=True
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )

    owner_name = column_property(
        func.coalesce(
            select(_owner_orbits.c.name)
            .where(_owner_orbits.c.id == orbit_id)
            .scalar_subquery(),
            select(func.coalesce(_owner_users.c.full_name, _owner_users.c.email))
            .where(_owner_users.c.id == user_id)
            .scalar_subquery(),
        ),
        expire_on_flush=False,
    )

    @property
    def owner_id(self) -> uuid.UUID | None:
        return self.orbit_id if self.level == "orbit" else self.user_id

    @property
    def gateway_pairing(self) -> str | None:
        if self.transport == PRISMA_CLIENT and self.paired_at and self.api_key_hash:
            return pairing_fingerprint(self.api_key_hash)
        return None

    @property
    def supports_memory(self) -> bool:
        return self.capabilities.get("memory", {}).get("version") == 1

    @property
    def supports_skills(self) -> bool:
        return self.capabilities.get("skills", {}).get("version") == 1

    @property
    def supports_secrets(self) -> bool:
        return self.capabilities.get("secrets", {}).get("version") == 1

    @property
    def last_connection_at(self) -> datetime | None:
        if self.reconnected_at is None or self.declared_at is None:
            return self.reconnected_at or self.declared_at
        return max(self.declared_at, self.reconnected_at)

    def _offline_start(self, now: datetime) -> datetime:
        if self.offline_since is not None:
            return self.offline_since
        if self.transport == PRISMA_CLIENT and self.last_seen_at:
            return min(now, self.last_seen_at + ONLINE_WINDOW)
        return now

    def offline_time_at(self, now: datetime) -> timedelta:
        return self.offline_time + (now - self._offline_start(now))

    def observe_availability(self, now: datetime, *, online: bool) -> None:
        if online and self.offline_since is not None:
            self.offline_time = self.offline_time_at(now)
            self.reconnected_at = now
            self.offline_since = None
        elif not online and self.offline_since is None:
            self.offline_since = self._offline_start(now)

    def mark_seen(self, now: datetime) -> None:
        if (
            self.offline_since
            or self.last_seen_at is None
            or now - self.last_seen_at >= ONLINE_WINDOW
        ):
            self.offline_time = self.offline_time_at(now)
            self.reconnected_at = now
            self.offline_since = None
        self.last_seen_at = now

    def advance_backup_schedule(self, now: datetime) -> None:
        self.next_backup_at = (
            now + timedelta(days=1 if self.backup_schedule == "daily" else 7)
            if self.backup_schedule and self.supports_memory
            else None
        )

    def installed_version(self) -> Version | None:
        try:
            return Version(self.client_version) if self.client_version else None
        except InvalidVersion:
            return None

    @property
    def supports_client_update(self) -> bool:
        return self.capabilities.get("update", {}).get("version") == 1

    @property
    def installed_update(self) -> bool:
        installed = self.installed_version()
        return (
            self.update_version is not None
            and installed is not None
            and installed >= Version(self.update_version)
        )

    @property
    def client_update(self) -> AgentClientUpdate | None:
        if (
            self.paired_at is None
            or self.retired_at is not None
            or not self.supports_client_update
        ):
            return None
        if (
            self.update_version
            and not self.installed_update
            and not self.update_failure
        ):
            return AgentClientUpdate(status="updating", version=self.update_version)
        latest = config.PRISMA_CLIENT_VERSION
        installed = self.installed_version()
        if installed is None or installed >= Version(latest):
            return None
        if (
            self.update_failure
            and self.update_version
            and Version(self.update_version) == Version(latest)
        ):
            return AgentClientUpdate(
                status="failed", version=latest, reason=self.update_failure
            )
        return AgentClientUpdate(status="available", version=latest)

    def clear_client_update(self) -> None:
        self.update_message_id = None
        self.update_version = None
        self.update_failure = None

    @property
    def status(self) -> AgentStatus:
        if self.retired_at is not None:
            return "retired"
        return agent_status(self)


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

    lifetime = timedelta(days=30)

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

    @property
    def expires_at(self) -> datetime:
        return self.created_at + self.lifetime

    @classmethod
    def expired(cls, now: datetime) -> ColumnElement[bool]:
        return cls.created_at <= now - cls.lifetime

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
