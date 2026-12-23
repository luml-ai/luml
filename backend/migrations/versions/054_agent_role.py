"""Store each agent's Role across pairings."""

import sqlalchemy as sa
from alembic import op

revision: str = "054"
down_revision: str = "053"


def upgrade() -> None:
    op.add_column(
        "agents", sa.Column("role", sa.Text(), nullable=False, server_default="")
    )


def downgrade() -> None:
    op.drop_column("agents", "role")
