"""Record the transport that takes queued messages to each agent."""

import sqlalchemy as sa
from alembic import op

revision: str = "065"
down_revision: str = "064"


def upgrade() -> None:
    op.add_column(
        "agents",
        sa.Column(
            "transport",
            sa.String(),
            server_default="prisma_client",
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_column("agents", "transport")
