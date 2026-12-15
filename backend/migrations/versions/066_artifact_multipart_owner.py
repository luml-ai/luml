import sqlalchemy as sa
from alembic import op

revision: str = "066"
down_revision: str = "065"


def upgrade() -> None:
    op.add_column("artifacts", sa.Column("multipart_owner_id", sa.UUID()))
    op.add_column("artifacts", sa.Column("multipart_upload_id", sa.String()))


def downgrade() -> None:
    op.drop_column("artifacts", "multipart_upload_id")
    op.drop_column("artifacts", "multipart_owner_id")
