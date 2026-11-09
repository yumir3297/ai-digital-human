"""Add source blocks and AI knowledge understanding records.

Revision ID: e91b4f7a23cd
Revises: d12a77c0e40e
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "e91b4f7a23cd"
down_revision: Union[str, None] = "d12a77c0e40e"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "knowledge_document_blocks",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("document_version_id", sa.String(length=36), nullable=False),
        sa.Column("block_index", sa.Integer(), nullable=False),
        sa.Column("block_type", sa.String(length=32), nullable=False, server_default="text"),
        sa.Column("title", sa.String(length=200), nullable=True),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("locator_json", sa.Text(), nullable=True),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["document_version_id"], ["source_document_versions.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("document_version_id", "block_index", name="uq_document_block_order"),
    )
    op.create_index("ix_knowledge_document_blocks_document_version_id", "knowledge_document_blocks", ["document_version_id"])
    op.create_index("ix_knowledge_document_blocks_content_hash", "knowledge_document_blocks", ["content_hash"])
    op.create_table(
        "knowledge_understanding_runs",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("document_version_id", sa.String(length=36), nullable=False),
        sa.Column("input_hash", sa.String(length=64), nullable=False),
        sa.Column("state", sa.String(length=24), nullable=False, server_default="queued"),
        sa.Column("model", sa.String(length=120), nullable=True),
        sa.Column("prompt_version", sa.String(length=32), nullable=False, server_default="knowledge-card-v1"),
        sa.Column("output_json", sa.Text(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["document_version_id"], ["source_document_versions.id"], ondelete="CASCADE"),
    )
    op.create_index("ix_knowledge_understanding_runs_document_version_id", "knowledge_understanding_runs", ["document_version_id"])
    op.create_index("ix_knowledge_understanding_runs_input_hash", "knowledge_understanding_runs", ["input_hash"])
    op.create_index("ix_knowledge_understanding_runs_state", "knowledge_understanding_runs", ["state"])
    op.create_table(
        "knowledge_revision_evidence",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("revision_id", sa.String(length=36), nullable=False),
        sa.Column("document_block_id", sa.String(length=36), nullable=False),
        sa.Column("quote", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["revision_id"], ["knowledge_revisions.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["document_block_id"], ["knowledge_document_blocks.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("revision_id", "document_block_id", name="uq_revision_evidence_block"),
    )
    op.create_index("ix_knowledge_revision_evidence_revision_id", "knowledge_revision_evidence", ["revision_id"])
    op.create_index("ix_knowledge_revision_evidence_document_block_id", "knowledge_revision_evidence", ["document_block_id"])
    op.create_table(
        "knowledge_revision_subject_links",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("revision_id", sa.String(length=36), nullable=False),
        sa.Column("subject_entry_id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["revision_id"], ["knowledge_revisions.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["subject_entry_id"], ["knowledge_entries.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("revision_id", "subject_entry_id", name="uq_revision_subject_link"),
    )
    op.create_index("ix_knowledge_revision_subject_links_revision_id", "knowledge_revision_subject_links", ["revision_id"])
    op.create_index("ix_knowledge_revision_subject_links_subject_entry_id", "knowledge_revision_subject_links", ["subject_entry_id"])


def downgrade() -> None:
    op.drop_table("knowledge_revision_subject_links")
    op.drop_table("knowledge_revision_evidence")
    op.drop_table("knowledge_understanding_runs")
    op.drop_table("knowledge_document_blocks")
