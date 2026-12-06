"""Store agent messages and pending package outcome notifications."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "053"
down_revision: str | None = "052"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "agent_messages",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column(
            "agent_id",
            sa.UUID(),
            sa.ForeignKey("agents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("package", sa.String(), nullable=False),
        sa.Column("type", sa.String(), nullable=False),
        sa.Column("key", sa.String()),
        sa.Column("content", sa.JSON(), nullable=False),
        sa.Column("position", sa.BigInteger(), sa.Identity(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(timezone=True)),
        sa.Column("status", sa.String()),
        sa.Column("reason", sa.String()),
    )
    op.create_index(
        "ix_agent_messages_agent_position", "agent_messages", ["agent_id", "position"]
    )
    for column in ("expires_at", "confirmed_at"):
        op.create_index(f"ix_agent_messages_{column}", "agent_messages", [column])
    op.create_table(
        "agent_message_outcomes",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column("agent_id", sa.UUID(), nullable=False),
        sa.Column("package", sa.String(), nullable=False),
        sa.Column("type", sa.String(), nullable=False),
        sa.Column("key", sa.String()),
        sa.Column("content", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("reason", sa.String()),
    )
    # Agent and organization deletion can cascade without loading a queue in Python.
    op.execute("""
        CREATE FUNCTION queue_undelivered_agent_message() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            INSERT INTO agent_message_outcomes
                (id, agent_id, package, type, key, content, status)
            VALUES
                (OLD.id, OLD.agent_id, OLD.package, OLD.type, OLD.key, OLD.content,
                 'not delivered');
            RETURN NULL;
        END
        $$
    """)
    op.execute("""
        CREATE TRIGGER report_undelivered_agent_message
        AFTER DELETE ON agent_messages FOR EACH ROW WHEN (OLD.confirmed_at IS NULL)
        EXECUTE FUNCTION queue_undelivered_agent_message()
    """)
    op.execute("""
        CREATE FUNCTION clear_retired_agent_queue() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            DELETE FROM agent_messages WHERE agent_id = NEW.id;
            RETURN NULL;
        END
        $$
    """)
    op.execute("""
        CREATE TRIGGER clear_retired_agent_queue
        AFTER UPDATE OF retired_at ON agents FOR EACH ROW
        WHEN (OLD.retired_at IS NULL AND NEW.retired_at IS NOT NULL)
        EXECUTE FUNCTION clear_retired_agent_queue()
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER clear_retired_agent_queue ON agents")
    op.execute("DROP FUNCTION clear_retired_agent_queue()")
    op.drop_table("agent_messages")
    op.execute("DROP FUNCTION queue_undelivered_agent_message()")
    op.drop_table("agent_message_outcomes")
