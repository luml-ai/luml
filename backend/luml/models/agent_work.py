from uuid import UUID, uuid4

from sqlalchemy import ForeignKey, ForeignKeyConstraint
from sqlalchemy.orm import Mapped, mapped_column

from luml.infra.agent_work import current_agent_name
from luml.models.base import Base


class AgentAuthorMixin:
    created_by_agent: Mapped[str | None] = mapped_column(default=current_agent_name)


class AgentWorkOrm(Base):
    __tablename__ = "agent_work"
    __table_args__ = (
        ForeignKeyConstraint(
            ["orbit_id", "agent_id"],
            ["orbit_agents.orbit_id", "orbit_agents.agent_id"],
            ondelete="CASCADE",
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    orbit_id: Mapped[UUID]
    agent_id: Mapped[UUID]
    responsible_user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE")
    )
    token_hash: Mapped[str | None] = mapped_column(unique=True)
    token_key_hash: Mapped[str | None]
