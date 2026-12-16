import uuid
from datetime import datetime

from sqlalchemy import UUID, BigInteger, CheckConstraint, DateTime, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from luml.models.base import Base, TimestampMixin
from luml.schemas.belts import Belt


class BeltOrm(TimestampMixin, Base):
    __tablename__ = "belts"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('uncharted', 'counted', 'charted')", name="belts_kind"
        ),
        CheckConstraint(
            "highest_chunk_number IS NULL OR "
            "(kind = 'counted' AND highest_chunk_number >= 0)",
            name="belts_highest_chunk_number",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid7
    )
    orbit_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("orbits.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("belts.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    kind: Mapped[str] = mapped_column(String, nullable=False)
    highest_chunk_number: Mapped[int | None] = mapped_column(BigInteger)
    bucket_location: Mapped[str] = mapped_column(String, nullable=False)
    locked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    deleting_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    def __repr__(self) -> str:
        return f"Belt(id={self.id!r}, kind={self.kind!r})"

    def to_belt(self) -> Belt:
        return Belt.model_validate(self)


class ChartedChunkOrm(Base):
    __tablename__ = "charted_chunks"
    __table_args__ = (
        CheckConstraint(
            "(size IS NULL AND checksum IS NULL) OR "
            "(size IS NOT NULL AND size >= 0 AND checksum IS NOT NULL "
            "AND btrim(checksum) <> '')",
            name="charted_chunks_confirmation",
        ),
    )

    belt_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("belts.id", ondelete="CASCADE"), primary_key=True
    )
    name: Mapped[str] = mapped_column(String(255), primary_key=True)
    size: Mapped[int | None] = mapped_column(BigInteger)
    checksum: Mapped[str | None] = mapped_column(String(255))
