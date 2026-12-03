"""default organization members and satellites limits to 1

Revision ID: 049
Revises: 048
Create Date: 2026-12-03 12:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "049"
down_revision: str | None = "048"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column(
        "organizations",
        "members_limit",
        existing_type=sa.Integer(),
        server_default="1",
        existing_nullable=False,
    )
    op.alter_column(
        "organizations",
        "satellites_limit",
        existing_type=sa.Integer(),
        server_default="1",
        existing_nullable=False,
    )


def downgrade() -> None:
    op.alter_column(
        "organizations",
        "satellites_limit",
        existing_type=sa.Integer(),
        server_default="2",
        existing_nullable=False,
    )
    op.alter_column(
        "organizations",
        "members_limit",
        existing_type=sa.Integer(),
        server_default="3",
        existing_nullable=False,
    )
