"""Store role-free agent memberships in orbits."""

import sqlalchemy as sa
from alembic import op

revision: str = "055"
down_revision: str = "054"


def upgrade() -> None:
    op.create_table(
        "orbit_agents",
        sa.Column(
            "orbit_id",
            sa.UUID(),
            sa.ForeignKey("orbits.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "agent_id",
            sa.UUID(),
            sa.ForeignKey("agents.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "added_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index("ix_orbit_agents_agent_id", "orbit_agents", ["agent_id"])


def downgrade() -> None:
    op.drop_table("orbit_agents")
