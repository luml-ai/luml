"""Track pending and confirmed chunks of charted belts."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "068"
down_revision: str = "067"


def upgrade() -> None:
    op.create_table(
        "charted_chunks",
        sa.Column(
            "belt_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("belts.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("name", sa.String(255), primary_key=True),
        sa.Column("size", sa.BigInteger()),
        sa.Column("checksum", sa.String(255)),
        sa.CheckConstraint(
            "(size IS NULL AND checksum IS NULL) OR "
            "(size IS NOT NULL AND size >= 0 AND checksum IS NOT NULL "
            "AND btrim(checksum) <> '')",
            name="charted_chunks_confirmation",
        ),
    )


def downgrade() -> None:
    op.execute("LOCK TABLE charted_chunks IN ACCESS EXCLUSIVE MODE")
    if op.get_bind().scalar(sa.text("SELECT EXISTS (SELECT FROM charted_chunks)")):
        raise RuntimeError("Cannot downgrade while charted chunks are registered")
    op.drop_table("charted_chunks")
