"""Scope agent activity to work opened by a package."""

import sqlalchemy as sa
from alembic import op

revision: str = "056"
down_revision: str = "055"

AGENT_AUTHORED_TABLES = (
    "collections",
    "orbit_secrets",
    "satellites",
    "tracks",
    "track_stages",
)
FLOW_NAME_CONSTRAINT = "flows_orbit_id_user_id_name_key"


def upgrade() -> None:
    op.create_table(
        "agent_work",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column("orbit_id", sa.UUID(), nullable=False),
        sa.Column("agent_id", sa.UUID(), nullable=False),
        sa.Column(
            "responsible_user_id",
            sa.UUID(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["orbit_id", "agent_id"],
            ["orbit_agents.orbit_id", "orbit_agents.agent_id"],
            ondelete="CASCADE",
        ),
    )
    for table in AGENT_AUTHORED_TABLES:
        op.add_column(table, sa.Column("created_by_agent", sa.String()))
    op.add_column("live_sessions", sa.Column("agent_id", sa.UUID()))
    op.add_column("live_sessions", sa.Column("agent_name", sa.String()))
    op.add_column("flows", sa.Column("agent_id", sa.UUID()))
    for table in ("flows", "live_sessions"):
        op.create_check_constraint(
            f"{table}_has_owner", table, "user_id IS NOT NULL OR agent_id IS NOT NULL"
        )
    for table in ("flows", "live_sessions", "live_session_tokens"):
        op.alter_column(table, "user_id", nullable=True)
    op.drop_constraint(FLOW_NAME_CONSTRAINT, "flows", type_="unique")
    op.create_unique_constraint(
        FLOW_NAME_CONSTRAINT,
        "flows",
        ["orbit_id", "user_id", "agent_id", "name"],
        postgresql_nulls_not_distinct=True,
    )
    op.add_column(
        "live_session_tokens",
        sa.Column(
            "work_id", sa.UUID(), sa.ForeignKey("agent_work.id", ondelete="CASCADE")
        ),
    )


def downgrade() -> None:
    if op.get_bind().scalar(
        sa.text("SELECT EXISTS (SELECT FROM live_sessions WHERE agent_id IS NOT NULL)")
    ):
        raise RuntimeError("Cannot downgrade while agent-owned sessions exist")
    for table in ("flows", "live_sessions", "live_session_tokens"):
        op.alter_column(table, "user_id", nullable=False)
    for table in ("flows", "live_sessions"):
        op.drop_constraint(f"{table}_has_owner", table, type_="check")
    op.drop_column("live_session_tokens", "work_id")
    op.drop_constraint(FLOW_NAME_CONSTRAINT, "flows", type_="unique")
    op.drop_column("flows", "agent_id")
    op.create_unique_constraint(
        FLOW_NAME_CONSTRAINT, "flows", ["orbit_id", "user_id", "name"]
    )
    op.drop_column("live_sessions", "agent_name")
    op.drop_column("live_sessions", "agent_id")
    for table in AGENT_AUTHORED_TABLES:
        op.drop_column(table, "created_by_agent")
    op.drop_table("agent_work")
