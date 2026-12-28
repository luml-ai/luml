"""terms acceptances

Revision ID: 052
Revises: 051
Create Date: 2026-12-25 23:46:49.617719

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "052"
down_revision: str | None = "051"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "terms_acceptances",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("version", sa.String(), nullable=False),
        sa.Column("method", sa.String(), nullable=False),
        sa.Column(
            "accepted_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("account_deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "user_id", "version", name="uq_terms_acceptances_user_version"
        ),
    )
    op.create_index(
        "ix_terms_acceptances_account_deleted_at",
        "terms_acceptances",
        ["account_deleted_at"],
        unique=False,
        postgresql_where=sa.text("account_deleted_at IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index(
        "ix_terms_acceptances_account_deleted_at",
        table_name="terms_acceptances",
        postgresql_where=sa.text("account_deleted_at IS NOT NULL"),
    )
    op.drop_table("terms_acceptances")
