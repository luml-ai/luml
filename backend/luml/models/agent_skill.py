import uuid

from sqlalchemy import UUID, ForeignKey, Integer, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from luml.models.base import Base, TimestampMixin


class AgentSkillOrm(TimestampMixin, Base):
    """A skill of the organization given to an agent.

    With `stage_id` the agent follows that stage, without it the agent is pinned to
    `entry_id`. `entry_id` and `version` name the version the agent gets now; a
    follower keeps them while no version holds its stage, and `version` outlives a
    deleted version.
    """

    __tablename__ = "agent_skills"
    __table_args__ = (
        UniqueConstraint("agent_id", "track_id", name="uq_agent_skills_agent_track"),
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
    track_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tracks.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    stage_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("track_stages.id", ondelete="SET NULL"),
        nullable=True,
    )
    entry_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("track_entries.id", ondelete="SET NULL"),
        nullable=True,
    )
    version: Mapped[int | None] = mapped_column(Integer, nullable=True)
