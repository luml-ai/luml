"""Give agents secrets: the organization's, given one by one, and their own."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "064"
down_revision: str = "063"


def upgrade() -> None:
    op.create_table(
        "agent_secrets",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "organization_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "agent_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("agents.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("value", sa.String(), nullable=False),
        sa.Column(
            "tags",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="[]",
            nullable=False,
        ),
        sa.Column("created_by_user", sa.String(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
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
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "agent_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("agents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "secret_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("agent_secrets.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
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


def downgrade() -> None:
    op.drop_table("agent_secret_grants")
    op.drop_table("agent_secrets")
