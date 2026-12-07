"""Give each piece of agent work its own token."""

import sqlalchemy as sa
from alembic import op

revision: str = "061"
down_revision: str = "060"


def upgrade() -> None:
    op.add_column("agent_work", sa.Column("token_hash", sa.String()))
    op.add_column("agent_work", sa.Column("token_key_hash", sa.String()))
    op.create_unique_constraint(
        "agent_work_token_hash_key", "agent_work", ["token_hash"]
    )


def downgrade() -> None:
    op.drop_constraint("agent_work_token_hash_key", "agent_work", type_="unique")
    op.drop_column("agent_work", "token_key_hash")
    op.drop_column("agent_work", "token_hash")
