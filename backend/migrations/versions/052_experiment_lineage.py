"""Keep tracker identity for experiment snapshots and deleted lineage inputs."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "052"
down_revision = "051"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("artifacts", sa.Column("experiment_origin", JSONB))
    op.add_column("lineage_nodes", sa.Column("experiment_id", sa.String()))
    op.execute("""
        UPDATE artifacts SET experiment_origin = jsonb_build_object(
            'id', manifest #>> '{payload,local_experiment_id}'
        ) WHERE type = 'experiment'
          AND jsonb_typeof(manifest #> '{payload,local_experiment_id}') = 'string'
    """)
    op.execute("""
        UPDATE lineage_nodes n SET experiment_id = a.experiment_origin ->> 'id'
        FROM artifacts a WHERE n.artifact_id = a.id AND a.experiment_origin IS NOT NULL
    """)


def downgrade() -> None:
    op.drop_column("lineage_nodes", "experiment_id")
    op.drop_column("artifacts", "experiment_origin")
