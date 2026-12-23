import uuid

from sqlalchemy import UUID, ForeignKey, Index, String, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from luml.models.base import Base, TimestampMixin


class AgentSecretOrm(TimestampMixin, Base):
    """A secret of the organization, or with `agent_id` an own secret of that agent.

    `value` is encrypted and only ever decrypted for the agent that has it.
    """

    __tablename__ = "agent_secrets"
    __table_args__ = (
        Index(
            "uq_agent_secrets_organization_name",
            "organization_id",
            "name",
            unique=True,
            postgresql_where=text("agent_id IS NULL"),
        ),
        Index(
            "uq_agent_secrets_agent_name",
            "agent_id",
            "name",
            unique=True,
            postgresql_where=text("agent_id IS NOT NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid7
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    agent_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("agents.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    name: Mapped[str] = mapped_column(String, nullable=False)
    value: Mapped[str] = mapped_column(String, nullable=False)
    tags: Mapped[list[str]] = mapped_column(JSONB, nullable=False, server_default="[]")
    created_by_user: Mapped[str] = mapped_column(String, nullable=False)


class AgentSecretGrantOrm(TimestampMixin, Base):
    """A secret of the organization given to an agent."""

    __tablename__ = "agent_secret_grants"
    __table_args__ = (
        UniqueConstraint(
            "agent_id", "secret_id", name="uq_agent_secret_grants_agent_secret"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid7
    )
    agent_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("agents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    secret_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("agent_secrets.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
