"""Schedule memory backups and retain checkpoint metadata."""

import sqlalchemy as sa
from alembic import op

revision: str = "058"
down_revision: str = "057"


def upgrade() -> None:
    op.add_column(
        "agents", sa.Column("backup_schedule", sa.String(), server_default="daily")
    )
    op.add_column("agents", sa.Column("next_backup_at", sa.DateTime(timezone=True)))
    op.add_column("agents", sa.Column("memory_message_id", sa.UUID()))
    op.add_column("agents", sa.Column("memory_error", sa.String()))
    op.add_column("agents", sa.Column("memory_error_at", sa.DateTime(timezone=True)))
    op.create_table(
        "agent_checkpoints",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column(
            "agent_id",
            sa.UUID(),
            sa.ForeignKey("agents.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("harness", sa.String(), nullable=False),
        sa.Column("size", sa.BigInteger(), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column(
            "taken_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )


def downgrade() -> None:
    op.drop_table("agent_checkpoints")
    for name in (
        "backup_schedule",
        "next_backup_at",
        "memory_message_id",
        "memory_error",
        "memory_error_at",
    ):
        op.drop_column("agents", name)
