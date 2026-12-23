"""Store package limit overrides and count organization agents."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "050"
down_revision: str | None = "049"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "organizations",
        sa.Column(
            "registered_limit_overrides", JSONB(), nullable=False, server_default="{}"
        ),
    )
    op.create_table(
        "agents",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column(
            "organization_id",
            sa.UUID(),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("retired_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_agents_organization_id", "agents", ["organization_id"])


def downgrade() -> None:
    op.drop_table("agents")
    op.drop_column("organizations", "registered_limit_overrides")
