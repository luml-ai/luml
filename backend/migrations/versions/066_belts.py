"""Belts: many objects under one prefix of an orbit's bucket, kept as one row."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "066"
down_revision: str = "065"


def upgrade() -> None:
    op.create_table(
        "belts",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "orbit_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("orbits.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "parent_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("belts.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("bucket_location", sa.String(), nullable=False),
        sa.Column("locked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleting_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "kind IN ('uncharted', 'counted', 'charted')", name="belts_kind"
        ),
    )
    op.create_index("ix_belts_orbit_id", "belts", ["orbit_id"])
    op.create_index("ix_belts_parent_id", "belts", ["parent_id"])


def downgrade() -> None:
    op.drop_table("belts")
