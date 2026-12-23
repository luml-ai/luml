"""Remember when an agent message was handed out to the agent."""

import sqlalchemy as sa
from alembic import op

revision: str = "059"
down_revision: str = "058"

REPORT_DELETED = """
    CREATE OR REPLACE FUNCTION queue_undelivered_agent_message() RETURNS trigger
    LANGUAGE plpgsql AS $$
    BEGIN
        INSERT INTO agent_message_outcomes
            (id, agent_id, package, type, key, content, status, reason)
        VALUES
            (OLD.id, OLD.agent_id, OLD.package, OLD.type, OLD.key, OLD.content,
             {status}, {reason});
        RETURN NULL;
    END
    $$
"""


def upgrade() -> None:
    op.add_column(
        "agent_messages", sa.Column("handed_out_at", sa.DateTime(timezone=True))
    )
    # Before 059 an update message lost its expiry when it was handed out.
    op.execute(
        "UPDATE agent_messages SET handed_out_at = now(), "
        "expires_at = now() + interval '1 day' WHERE expires_at IS NULL"
    )
    op.alter_column("agent_messages", "expires_at", nullable=False)
    # Expiry marks an abandoned hand-out as failed just before it deletes the row.
    op.execute(
        REPORT_DELETED.format(
            status="COALESCE(OLD.status, 'not delivered')", reason="OLD.reason"
        )
    )


def downgrade() -> None:
    op.execute(REPORT_DELETED.format(status="'not delivered'", reason="NULL"))
    op.alter_column("agent_messages", "expires_at", nullable=True)
    op.drop_column("agent_messages", "handed_out_at")
