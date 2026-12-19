"""Add minimal failure events for experimental backfill."""
from alembic import op
import sqlalchemy as sa

revision = "c54a6d2938e1"
down_revision = "b6d17e3c42a8"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "knowledge_evidence_backfill_failures",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("request_id", sa.String(36), nullable=False),
        sa.Column("revision_id", sa.String(36), nullable=False),
        sa.Column("actor_kind", sa.String(32), nullable=False),
        sa.Column("failure_kind", sa.String(32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_knowledge_evidence_backfill_failures_request_id", "knowledge_evidence_backfill_failures", ["request_id"])
    op.create_index("ix_knowledge_evidence_backfill_failures_revision_id", "knowledge_evidence_backfill_failures", ["revision_id"])


def downgrade():
    op.drop_index("ix_knowledge_evidence_backfill_failures_revision_id", table_name="knowledge_evidence_backfill_failures")
    op.drop_index("ix_knowledge_evidence_backfill_failures_request_id", table_name="knowledge_evidence_backfill_failures")
    op.drop_table("knowledge_evidence_backfill_failures")
