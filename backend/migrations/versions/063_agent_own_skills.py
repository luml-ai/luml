"""Let an agent have own skills: tracks that belong to one agent."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "063"
down_revision: str = "062"


def upgrade() -> None:
    op.add_column(
        "tracks",
        sa.Column(
            "agent_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("agents.id", name="tracks_agent_id_fkey", ondelete="CASCADE"),
            nullable=True,
        ),
    )
    op.create_index("ix_tracks_agent_id", "tracks", ["agent_id"])
    op.drop_constraint("tracks_scope", "tracks", type_="check")
    op.create_check_constraint(
        "tracks_scope",
        "tracks",
        "num_nonnulls(orbit_id, organization_id, agent_id) = 1",
    )
    op.create_index(
        "uq_tracks_agent_id_name",
        "tracks",
        ["agent_id", "name"],
        unique=True,
        postgresql_where=sa.text("agent_id IS NOT NULL"),
    )


def downgrade() -> None:
    own = "SELECT id FROM tracks WHERE agent_id IS NOT NULL"
    op.execute(
        "CREATE TEMP TABLE own_skill_artifacts ON COMMIT DROP AS "
        f"SELECT artifact_id FROM track_entries WHERE track_id IN ({own})"
    )
    op.execute(f"DELETE FROM track_entries WHERE track_id IN ({own})")
    op.execute(
        "DELETE FROM artifacts WHERE id IN "
        "(SELECT artifact_id FROM own_skill_artifacts)"
    )
    op.execute("DELETE FROM tracks WHERE agent_id IS NOT NULL")
    op.drop_index("uq_tracks_agent_id_name", table_name="tracks")
    op.drop_constraint("tracks_scope", "tracks", type_="check")
    op.create_check_constraint(
        "tracks_scope", "tracks", "num_nonnulls(orbit_id, organization_id) = 1"
    )
    op.drop_index("ix_tracks_agent_id", table_name="tracks")
    op.drop_column("tracks", "agent_id")
