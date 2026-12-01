"""Store dataset lineage."""
from alembic import op
import sqlalchemy as sa

revision = "001_dataset_lineage"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "csa_dataset_lineage",
        sa.Column("source_id", sa.UnicodeText, sa.ForeignKey("package.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("target_id", sa.UnicodeText, sa.ForeignKey("package.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("relation_type", sa.UnicodeText, primary_key=True),
        sa.Column("description_en", sa.UnicodeText, nullable=False, server_default=""),
        sa.Column("description_fr", sa.UnicodeText, nullable=False, server_default=""),
        sa.CheckConstraint("source_id <> target_id", name="csa_lineage_distinct_datasets"),
        sa.CheckConstraint("relation_type IN ('has_derivation', 'dependency_of', 'parent_of', 'related_to')",
                           name="csa_lineage_type"),
        sa.CheckConstraint("relation_type <> 'related_to' OR source_id < target_id",
                           name="csa_lineage_symmetric_order"),
    )
    op.create_index("csa_lineage_target_idx", "csa_dataset_lineage", ["target_id"])


def downgrade():
    op.drop_table("csa_dataset_lineage")
