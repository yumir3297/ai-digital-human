"""Store explicit, revision-bound human claim review receipts.

Revision ID: b4e6c819d250
Revises: f8a1b2c3d4e5
"""

from alembic import op
import sqlalchemy as sa

revision = "b4e6c819d250"
down_revision = "f8a1b2c3d4e5"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "knowledge_claim_reviews",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("entry_id", sa.Integer(), sa.ForeignKey("knowledge_entries.id", ondelete="CASCADE"), nullable=False),
        sa.Column("revision_id", sa.String(36), sa.ForeignKey("knowledge_revisions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("subject_entry_id", sa.Integer(), sa.ForeignKey("knowledge_entries.id", ondelete="CASCADE"), nullable=False),
        sa.Column("subject_revision_id", sa.String(36), nullable=False),
        sa.Column("attribute", sa.String(120), nullable=False),
        sa.Column("value", sa.String(500), nullable=False),
        sa.Column("conditions_json", sa.Text(), nullable=False),
        sa.Column("quote", sa.Text(), nullable=False),
        sa.Column("document_block_id", sa.String(36), sa.ForeignKey("knowledge_document_blocks.id", ondelete="CASCADE"), nullable=False),
        sa.Column("document_version_id", sa.String(36), sa.ForeignKey("source_document_versions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("block_content_sha256", sa.String(64), nullable=False),
        sa.Column("revision_content_sha256", sa.String(64), nullable=False),
        sa.Column("source_sha256", sa.String(64), nullable=False),
        sa.Column("reviewer_id", sa.String(120), nullable=False),
        sa.Column("decision", sa.String(16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("decision IN ('approved', 'rejected')", name="ck_claim_review_decision"),
    )
    op.create_index("ix_knowledge_claim_reviews_entry_id", "knowledge_claim_reviews", ["entry_id"])
    op.create_index("ix_knowledge_claim_reviews_revision_id", "knowledge_claim_reviews", ["revision_id"])


def downgrade():
    op.drop_index("ix_knowledge_claim_reviews_revision_id", table_name="knowledge_claim_reviews")
    op.drop_index("ix_knowledge_claim_reviews_entry_id", table_name="knowledge_claim_reviews")
    op.drop_table("knowledge_claim_reviews")
