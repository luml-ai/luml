"""Give the organization skills that its agents follow or pin."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "062"
down_revision: str = "061"


def upgrade() -> None:
    op.add_column(
        "organizations",
        sa.Column(
            "skills_bucket_secret_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey(
                "bucket_secrets.id",
                name="organizations_skills_bucket_secret_id_fkey",
                deferrable=True,
                initially="DEFERRED",
            ),
            nullable=True,
        ),
    )

    op.alter_column("tracks", "orbit_id", nullable=True)
    op.add_column(
        "tracks",
        sa.Column(
            "organization_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey(
                "organizations.id",
                name="tracks_organization_id_fkey",
                ondelete="CASCADE",
            ),
            nullable=True,
        ),
    )
    op.create_index("ix_tracks_organization_id", "tracks", ["organization_id"])
    op.create_check_constraint(
        "tracks_scope", "tracks", "num_nonnulls(orbit_id, organization_id) = 1"
    )
    op.create_index(
        "uq_tracks_organization_id_name",
        "tracks",
        ["organization_id", "name"],
        unique=True,
        postgresql_where=sa.text("organization_id IS NOT NULL"),
    )

    op.alter_column("artifacts", "collection_id", nullable=True)

    op.create_table(
        "agent_skills",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "agent_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("agents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "track_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tracks.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "stage_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("track_stages.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "entry_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("track_entries.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("version", sa.Integer(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("agent_id", "track_id", name="uq_agent_skills_agent_track"),
    )
    op.create_index("ix_agent_skills_agent_id", "agent_skills", ["agent_id"])
    op.create_index("ix_agent_skills_track_id", "agent_skills", ["track_id"])


def downgrade() -> None:
    op.drop_table("agent_skills")
    op.execute(
        "DELETE FROM track_entries WHERE track_id IN "
        "(SELECT id FROM tracks WHERE organization_id IS NOT NULL)"
    )
    op.execute("DELETE FROM artifacts WHERE collection_id IS NULL")
    op.execute("DELETE FROM tracks WHERE organization_id IS NOT NULL")
    op.alter_column("artifacts", "collection_id", nullable=False)
    op.drop_index("uq_tracks_organization_id_name", table_name="tracks")
    op.drop_constraint("tracks_scope", "tracks", type_="check")
    op.drop_index("ix_tracks_organization_id", table_name="tracks")
    op.drop_column("tracks", "organization_id")
    op.alter_column("tracks", "orbit_id", nullable=False)
    op.drop_column("organizations", "skills_bucket_secret_id")
