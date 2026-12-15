"""Track offline time and reconnections for polling agents."""

import sqlalchemy as sa
from alembic import op

revision: str = "066"
down_revision: str = "065"


def upgrade() -> None:
    op.add_column("agents", sa.Column("offline_since", sa.DateTime(timezone=True)))
    op.add_column("agents", sa.Column("declared_at", sa.DateTime(timezone=True)))
    op.add_column("agents", sa.Column("reconnected_at", sa.DateTime(timezone=True)))
    op.add_column(
        "agents",
        sa.Column(
            "offline_time", sa.Interval(), nullable=False, server_default="0 seconds"
        ),
    )


def downgrade() -> None:
    op.drop_column("agents", "offline_time")
    op.drop_column("agents", "declared_at")
    op.drop_column("agents", "reconnected_at")
    op.drop_column("agents", "offline_since")
