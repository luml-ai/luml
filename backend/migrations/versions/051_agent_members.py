"""Add member details and pairing keys to organization agents."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "051"
down_revision: str | None = "050"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "agents",
        sa.Column("name", sa.String(100), nullable=False, server_default="Agent"),
    )
    op.add_column(
        "agents",
        sa.Column("character", sa.String(), nullable=False, server_default="orbie"),
    )
    op.add_column(
        "agents", sa.Column("color", sa.String(), nullable=False, server_default="blue")
    )
    op.add_column(
        "agents",
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.add_column("agents", sa.Column("updated_at", sa.DateTime(timezone=True)))
    op.add_column("agents", sa.Column("harness", sa.String()))
    op.add_column("agents", sa.Column("api_key_hash", sa.String()))
    op.create_unique_constraint("uq_agents_api_key_hash", "agents", ["api_key_hash"])
    op.add_column(
        "agents",
        sa.Column(
            "bucket_secret_id",
            sa.UUID(),
            sa.ForeignKey("bucket_secrets.id", deferrable=True, initially="DEFERRED"),
        ),
    )


def downgrade() -> None:
    for column in (
        "bucket_secret_id",
        "api_key_hash",
        "harness",
        "updated_at",
        "created_at",
        "color",
        "character",
        "name",
    ):
        op.drop_column("agents", column)
