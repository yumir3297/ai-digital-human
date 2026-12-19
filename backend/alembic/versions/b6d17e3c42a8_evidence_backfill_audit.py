"""Record successful evidence backfills without storing source content."""
from alembic import op
import sqlalchemy as sa

revision = "b6d17e3c42a8"
down_revision = "a7c5e02d19f4"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "knowledge_evidence_backfill_audits",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("request_id", sa.String(128), nullable=False),
        sa.Column("actor_kind", sa.String(32), nullable=False),
        sa.Column("revision_id", sa.String(36), nullable=False),
        sa.Column("document_version_id", sa.String(36), nullable=False),
        sa.Column("block_id", sa.String(36), nullable=False),
        sa.Column("source_sha256", sa.String(64), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("locator_json", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_knowledge_evidence_backfill_audits_request_id", "knowledge_evidence_backfill_audits", ["request_id"])
    op.create_index("ix_knowledge_evidence_backfill_audits_revision_id", "knowledge_evidence_backfill_audits", ["revision_id"])


def downgrade():
    op.drop_index("ix_knowledge_evidence_backfill_audits_revision_id", table_name="knowledge_evidence_backfill_audits")
    op.drop_index("ix_knowledge_evidence_backfill_audits_request_id", table_name="knowledge_evidence_backfill_audits")
    op.drop_table("knowledge_evidence_backfill_audits")
