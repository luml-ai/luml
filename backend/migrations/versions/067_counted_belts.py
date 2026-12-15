"""Keep the highest chunk number handed out for each counted belt."""

import sqlalchemy as sa
from alembic import op

revision: str = "067"
down_revision: str = "066"


def upgrade() -> None:
    op.add_column("belts", sa.Column("highest_chunk_number", sa.BigInteger()))
    op.create_check_constraint(
        "belts_highest_chunk_number",
        "belts",
        "highest_chunk_number IS NULL OR "
        "(kind = 'counted' AND highest_chunk_number >= 0)",
    )


def downgrade() -> None:
    op.execute("LOCK TABLE belts IN ACCESS EXCLUSIVE MODE")
    if op.get_bind().scalar(
        sa.text(
            "SELECT EXISTS (SELECT FROM belts WHERE highest_chunk_number IS NOT NULL)"
        )
    ):
        raise RuntimeError("Cannot downgrade while belts have allocated chunk numbers")
    op.drop_constraint("belts_highest_chunk_number", "belts", type_="check")
    op.drop_column("belts", "highest_chunk_number")
