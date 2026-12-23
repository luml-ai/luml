"""Add agents with their messages, work, memory, skills and secrets, and belts."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "051"
down_revision: str | None = "050"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

AGENT_AUTHORED_TABLES = (
    "collections",
    "orbit_secrets",
    "satellites",
    "tracks",
    "track_stages",
)
FLOW_NAME_CONSTRAINT = "flows_orbit_id_user_id_name_key"

# Expiry marks an abandoned hand-out as failed just before it deletes the row.
QUEUE_UNDELIVERED_AGENT_MESSAGE = """
    CREATE FUNCTION queue_undelivered_agent_message() RETURNS trigger
    LANGUAGE plpgsql AS $$
    BEGIN
        INSERT INTO agent_message_outcomes
            (id, agent_id, package, type, key, content, status, reason)
        VALUES
            (OLD.id, OLD.agent_id, OLD.package, OLD.type, OLD.key, OLD.content,
             COALESCE(OLD.status, 'not delivered'), OLD.reason);
        RETURN NULL;
    END
    $$
"""


def _created_at() -> sa.Column:
    return sa.Column(
        "created_at",
        sa.DateTime(timezone=True),
        nullable=False,
        server_default=sa.func.now(),
    )


def _create_agents() -> None:
    op.create_table(
        "agents",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column(
            "organization_id",
            sa.UUID(),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("retired_at", sa.DateTime(timezone=True)),
        sa.Column("name", sa.String(100), nullable=False, server_default="Agent"),
        sa.Column("character", sa.String(), nullable=False, server_default="orbie"),
        sa.Column("color", sa.String(), nullable=False, server_default="blue"),
        _created_at(),
        sa.Column("updated_at", sa.DateTime(timezone=True)),
        sa.Column("harness", sa.String()),
        sa.Column("api_key_hash", sa.String()),
        sa.Column(
            "bucket_secret_id",
            sa.UUID(),
            sa.ForeignKey("bucket_secrets.id", deferrable=True, initially="DEFERRED"),
        ),
        sa.Column("llm", sa.String()),
        sa.Column("client_version", sa.String()),
        sa.Column("capabilities", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("paired_at", sa.DateTime(timezone=True)),
        sa.Column("last_seen_at", sa.DateTime(timezone=True)),
        sa.Column("role", sa.Text(), nullable=False, server_default=""),
        sa.Column("update_message_id", sa.UUID()),
        sa.Column("update_version", sa.String()),
        sa.Column("update_failure", sa.String()),
        sa.Column("backup_schedule", sa.String(), server_default="daily"),
        sa.Column("next_backup_at", sa.DateTime(timezone=True)),
        sa.Column("memory_message_id", sa.UUID()),
        sa.Column("memory_error", sa.String()),
        sa.Column("memory_error_at", sa.DateTime(timezone=True)),
        sa.Column("level", sa.String(), nullable=False, server_default="organization"),
        sa.Column(
            "orbit_id", sa.UUID(), sa.ForeignKey("orbits.id", ondelete="SET NULL")
        ),
        sa.Column("user_id", sa.UUID(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column(
            "transport", sa.String(), nullable=False, server_default="prisma_client"
        ),
        sa.Column("offline_since", sa.DateTime(timezone=True)),
        sa.Column("declared_at", sa.DateTime(timezone=True)),
        sa.Column("reconnected_at", sa.DateTime(timezone=True)),
        sa.Column(
            "offline_time", sa.Interval(), nullable=False, server_default="0 seconds"
        ),
        sa.UniqueConstraint("api_key_hash", name="uq_agents_api_key_hash"),
        sa.CheckConstraint(
            "level IN ('organization', 'orbit', 'personal')", name="agents_level"
        ),
        sa.CheckConstraint(
            "(level = 'orbit' OR orbit_id IS NULL) "
            "AND (level = 'personal' OR user_id IS NULL)",
            name="agents_level_owner",
        ),
    )
    for column in ("organization_id", "orbit_id", "user_id"):
        op.create_index(f"ix_agents_{column}", "agents", [column])


def _create_agent_messages() -> None:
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
        sa.Column("handed_out_at", sa.DateTime(timezone=True)),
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
    op.execute(QUEUE_UNDELIVERED_AGENT_MESSAGE)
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


def _create_agent_work() -> None:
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
        sa.Column("token_hash", sa.String()),
        sa.Column("token_key_hash", sa.String()),
        sa.ForeignKeyConstraint(
            ["orbit_id", "agent_id"],
            ["orbit_agents.orbit_id", "orbit_agents.agent_id"],
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint("token_hash", name="agent_work_token_hash_key"),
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


def _create_agent_checkpoints() -> None:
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


def _create_skills() -> None:
    op.add_column(
        "organizations",
        sa.Column(
            "skills_bucket_secret_id",
            sa.UUID(),
            sa.ForeignKey(
                "bucket_secrets.id",
                name="organizations_skills_bucket_secret_id_fkey",
                deferrable=True,
                initially="DEFERRED",
            ),
        ),
    )
    op.alter_column("tracks", "orbit_id", nullable=True)
    op.add_column(
        "tracks",
        sa.Column(
            "organization_id",
            sa.UUID(),
            sa.ForeignKey(
                "organizations.id",
                name="tracks_organization_id_fkey",
                ondelete="CASCADE",
            ),
        ),
    )
    op.add_column(
        "tracks",
        sa.Column(
            "agent_id",
            sa.UUID(),
            sa.ForeignKey("agents.id", name="tracks_agent_id_fkey", ondelete="CASCADE"),
        ),
    )
    op.create_check_constraint(
        "tracks_scope",
        "tracks",
        "num_nonnulls(orbit_id, organization_id, agent_id) = 1",
    )
    for scope in ("organization_id", "agent_id"):
        op.create_index(f"ix_tracks_{scope}", "tracks", [scope])
        op.create_index(
            f"uq_tracks_{scope}_name",
            "tracks",
            [scope, "name"],
            unique=True,
            postgresql_where=sa.text(f"{scope} IS NOT NULL"),
        )
    op.alter_column("artifacts", "collection_id", nullable=True)
    op.create_table(
        "agent_skills",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column(
            "agent_id",
            sa.UUID(),
            sa.ForeignKey("agents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "track_id",
            sa.UUID(),
            sa.ForeignKey("tracks.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "stage_id", sa.UUID(), sa.ForeignKey("track_stages.id", ondelete="SET NULL")
        ),
        sa.Column(
            "entry_id",
            sa.UUID(),
            sa.ForeignKey("track_entries.id", ondelete="SET NULL"),
        ),
        sa.Column("version", sa.Integer()),
        _created_at(),
        sa.Column("updated_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("agent_id", "track_id", name="uq_agent_skills_agent_track"),
    )
    op.create_index("ix_agent_skills_agent_id", "agent_skills", ["agent_id"])
    op.create_index("ix_agent_skills_track_id", "agent_skills", ["track_id"])


def _create_secrets() -> None:
    op.create_table(
        "agent_secrets",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column(
            "organization_id",
            sa.UUID(),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "agent_id", sa.UUID(), sa.ForeignKey("agents.id", ondelete="CASCADE")
        ),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("value", sa.String(), nullable=False),
        sa.Column("tags", JSONB(), nullable=False, server_default="[]"),
        sa.Column("created_by_user", sa.String(), nullable=False),
        _created_at(),
        sa.Column("updated_at", sa.DateTime(timezone=True)),
    )
    op.create_index(
        "ix_agent_secrets_organization_id", "agent_secrets", ["organization_id"]
    )
    op.create_index("ix_agent_secrets_agent_id", "agent_secrets", ["agent_id"])
    op.create_index(
        "uq_agent_secrets_organization_name",
        "agent_secrets",
        ["organization_id", "name"],
        unique=True,
        postgresql_where=sa.text("agent_id IS NULL"),
    )
    op.create_index(
        "uq_agent_secrets_agent_name",
        "agent_secrets",
        ["agent_id", "name"],
        unique=True,
        postgresql_where=sa.text("agent_id IS NOT NULL"),
    )
    op.create_table(
        "agent_secret_grants",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column(
            "agent_id",
            sa.UUID(),
            sa.ForeignKey("agents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "secret_id",
            sa.UUID(),
            sa.ForeignKey("agent_secrets.id", ondelete="CASCADE"),
            nullable=False,
        ),
        _created_at(),
        sa.Column("updated_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint(
            "agent_id", "secret_id", name="uq_agent_secret_grants_agent_secret"
        ),
    )
    op.create_index(
        "ix_agent_secret_grants_agent_id", "agent_secret_grants", ["agent_id"]
    )
    op.create_index(
        "ix_agent_secret_grants_secret_id", "agent_secret_grants", ["secret_id"]
    )


def _create_belts() -> None:
    op.create_table(
        "belts",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column(
            "orbit_id",
            sa.UUID(),
            sa.ForeignKey("orbits.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "parent_id", sa.UUID(), sa.ForeignKey("belts.id", ondelete="CASCADE")
        ),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("bucket_location", sa.String(), nullable=False),
        sa.Column("locked_at", sa.DateTime(timezone=True)),
        sa.Column("deleting_at", sa.DateTime(timezone=True)),
        _created_at(),
        sa.Column("updated_at", sa.DateTime(timezone=True)),
        sa.Column("highest_chunk_number", sa.BigInteger()),
        sa.CheckConstraint(
            "kind IN ('uncharted', 'counted', 'charted')", name="belts_kind"
        ),
        sa.CheckConstraint(
            "highest_chunk_number IS NULL OR "
            "(kind = 'counted' AND highest_chunk_number >= 0)",
            name="belts_highest_chunk_number",
        ),
    )
    op.create_index("ix_belts_orbit_id", "belts", ["orbit_id"])
    op.create_index("ix_belts_parent_id", "belts", ["parent_id"])
    op.create_table(
        "charted_chunks",
        sa.Column(
            "belt_id",
            sa.UUID(),
            sa.ForeignKey("belts.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("name", sa.String(255), primary_key=True),
        sa.Column("size", sa.BigInteger()),
        sa.Column("checksum", sa.String(255)),
        sa.CheckConstraint(
            "(size IS NULL AND checksum IS NULL) OR "
            "(size IS NOT NULL AND size >= 0 AND checksum IS NOT NULL "
            "AND btrim(checksum) <> '')",
            name="charted_chunks_confirmation",
        ),
    )


def upgrade() -> None:
    op.add_column(
        "organizations",
        sa.Column(
            "registered_limit_overrides", JSONB(), nullable=False, server_default="{}"
        ),
    )
    _create_agents()
    _create_agent_messages()
    _create_agent_work()
    _create_agent_checkpoints()
    _create_skills()
    _create_secrets()
    op.add_column("artifacts", sa.Column("multipart_owner_id", sa.UUID()))
    op.add_column("artifacts", sa.Column("multipart_upload_id", sa.String()))
    _create_belts()


def _refuse_lossy_downgrade() -> None:
    op.execute("LOCK TABLE belts, charted_chunks IN ACCESS EXCLUSIVE MODE")
    checks = (
        ("SELECT EXISTS (SELECT FROM charted_chunks)", "charted chunks are registered"),
        (
            "SELECT EXISTS (SELECT FROM belts WHERE highest_chunk_number IS NOT NULL)",
            "belts have allocated chunk numbers",
        ),
        (
            "SELECT EXISTS (SELECT FROM live_sessions WHERE agent_id IS NOT NULL)",
            "agent-owned sessions exist",
        ),
    )
    for query, reason in checks:
        if op.get_bind().scalar(sa.text(query)):
            raise RuntimeError(f"Cannot downgrade while {reason}")


def _drop_skill_tracks() -> None:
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
    op.drop_table("agent_skills")
    op.execute(
        "DELETE FROM track_entries WHERE track_id IN "
        "(SELECT id FROM tracks WHERE organization_id IS NOT NULL)"
    )
    op.execute("DELETE FROM artifacts WHERE collection_id IS NULL")
    op.execute("DELETE FROM tracks WHERE organization_id IS NOT NULL")
    op.alter_column("artifacts", "collection_id", nullable=False)
    op.drop_constraint("tracks_scope", "tracks", type_="check")
    for scope in ("agent_id", "organization_id"):
        op.drop_index(f"uq_tracks_{scope}_name", table_name="tracks")
        op.drop_index(f"ix_tracks_{scope}", table_name="tracks")
        op.drop_column("tracks", scope)
    op.alter_column("tracks", "orbit_id", nullable=False)
    op.drop_column("organizations", "skills_bucket_secret_id")


def _drop_agent_work() -> None:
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
    op.drop_table("orbit_agents")


def downgrade() -> None:
    _refuse_lossy_downgrade()
    op.drop_table("charted_chunks")
    op.drop_table("belts")
    op.drop_column("artifacts", "multipart_upload_id")
    op.drop_column("artifacts", "multipart_owner_id")
    op.drop_table("agent_secret_grants")
    op.drop_table("agent_secrets")
    _drop_skill_tracks()
    op.drop_table("agent_checkpoints")
    _drop_agent_work()
    op.execute("DROP TRIGGER clear_retired_agent_queue ON agents")
    op.execute("DROP FUNCTION clear_retired_agent_queue()")
    op.drop_table("agent_messages")
    op.execute("DROP FUNCTION queue_undelivered_agent_message()")
    op.drop_table("agent_message_outcomes")
    op.drop_table("agents")
    op.drop_column("organizations", "registered_limit_overrides")
