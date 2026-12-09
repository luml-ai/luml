"""Give agents a level and the orbit or user it belongs to."""

import sqlalchemy as sa
from alembic import op

revision: str = "060"
down_revision: str = "059"


def upgrade() -> None:
    op.add_column(
        "agents",
        sa.Column("level", sa.String(), nullable=False, server_default="organization"),
    )
    op.add_column(
        "agents",
        sa.Column(
            "orbit_id", sa.UUID(), sa.ForeignKey("orbits.id", ondelete="SET NULL")
        ),
    )
    op.add_column(
        "agents",
        sa.Column("user_id", sa.UUID(), sa.ForeignKey("users.id", ondelete="SET NULL")),
    )
    op.create_index("ix_agents_orbit_id", "agents", ["orbit_id"])
    op.create_index("ix_agents_user_id", "agents", ["user_id"])
    op.create_check_constraint(
        "agents_level", "agents", "level IN ('organization', 'orbit', 'personal')"
    )
    op.create_check_constraint(
        "agents_level_owner",
        "agents",
        "(level = 'orbit' OR orbit_id IS NULL) "
        "AND (level = 'personal' OR user_id IS NULL)",
    )


def downgrade() -> None:
    op.drop_constraint("agents_level_owner", "agents", type_="check")
    op.drop_constraint("agents_level", "agents", type_="check")
    op.drop_index("ix_agents_user_id", "agents")
    op.drop_index("ix_agents_orbit_id", "agents")
    op.drop_column("agents", "user_id")
    op.drop_column("agents", "orbit_id")
    op.drop_column("agents", "level")
