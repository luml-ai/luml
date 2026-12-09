"""Record agent declarations and presence."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "052"
down_revision: str | None = "051"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("agents", sa.Column("llm", sa.String()))
    op.add_column("agents", sa.Column("client_version", sa.String()))
    op.add_column(
        "agents",
        sa.Column("capabilities", sa.JSON(), nullable=False, server_default="{}"),
    )
    op.add_column("agents", sa.Column("paired_at", sa.DateTime(timezone=True)))
    op.add_column("agents", sa.Column("last_seen_at", sa.DateTime(timezone=True)))


def downgrade() -> None:
    for column in (
        "last_seen_at",
        "paired_at",
        "capabilities",
        "client_version",
        "llm",
    ):
        op.drop_column("agents", column)
