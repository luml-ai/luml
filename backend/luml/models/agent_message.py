from datetime import datetime
from uuid import UUID

from sqlalchemy import JSON, BigInteger, DateTime, ForeignKey, Identity, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from luml.models.base import Base
from luml.schemas.agent_message import MessageContent


class MessageFields:
    id: Mapped[UUID] = mapped_column(primary_key=True)
    type: Mapped[str] = mapped_column(String)
    key: Mapped[str | None] = mapped_column(String)
    content: Mapped[MessageContent] = mapped_column(JSON)


class AgentMessageOrm(MessageFields, Base):
    __tablename__ = "agent_messages"
    __table_args__ = (
        Index("ix_agent_messages_agent_position", "agent_id", "position"),
    )

    agent_id: Mapped[UUID] = mapped_column(ForeignKey("agents.id", ondelete="CASCADE"))
    package: Mapped[str] = mapped_column(String)
    position: Mapped[int] = mapped_column(BigInteger, Identity())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    handed_out_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    confirmed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), index=True
    )
    status: Mapped[str | None] = mapped_column(String)
    reason: Mapped[str | None] = mapped_column(String)


class AgentMessageOutcomeOrm(MessageFields, Base):
    __tablename__ = "agent_message_outcomes"

    agent_id: Mapped[UUID] = mapped_column()
    package: Mapped[str] = mapped_column(String)
    status: Mapped[str] = mapped_column(String)
    reason: Mapped[str | None] = mapped_column(String)
