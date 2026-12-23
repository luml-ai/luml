"""Remember the current client update request and its outcome."""

import sqlalchemy as sa
from alembic import op

revision: str = "057"
down_revision: str = "056"


def upgrade() -> None:
    op.alter_column("agent_messages", "expires_at", nullable=True)
    op.add_column("agents", sa.Column("update_message_id", sa.UUID()))
    op.add_column("agents", sa.Column("update_version", sa.String()))
    op.add_column("agents", sa.Column("update_failure", sa.String()))


def downgrade() -> None:
    op.execute(
        "UPDATE agent_messages SET expires_at = now() + interval '1 day' "
        "WHERE expires_at IS NULL"
    )
    op.alter_column("agent_messages", "expires_at", nullable=False)
    op.drop_column("agents", "update_failure")
    op.drop_column("agents", "update_version")
    op.drop_column("agents", "update_message_id")
