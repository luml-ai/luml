import uuid
from datetime import datetime

from sqlalchemy import UUID, DateTime, Index, String, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from luml.models.base import Base


class TermsAcceptanceOrm(Base):
    __tablename__ = "terms_acceptances"
    __table_args__ = (
        UniqueConstraint(
            "user_id", "version", name="uq_terms_acceptances_user_version"
        ),
        Index(
            "ix_terms_acceptances_account_deleted_at",
            "account_deleted_at",
            postgresql_where=text("account_deleted_at IS NOT NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID, primary_key=True, default=uuid.uuid7)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID)
    version: Mapped[str] = mapped_column(String)
    method: Mapped[str] = mapped_column(String)
    accepted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    account_deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
