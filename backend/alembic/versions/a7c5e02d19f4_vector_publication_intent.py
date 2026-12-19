"""Persist vector writes before external side effects.

Revision ID: a7c5e02d19f4
Revises: d4f1a8c2b7e9
"""
from alembic import op
import sqlalchemy as sa

revision = "a7c5e02d19f4"
down_revision = "d4f1a8c2b7e9"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "knowledge_vector_publication_intents",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("job_id", sa.String(36), nullable=False),
        sa.Column("index_identity", sa.Text(), nullable=False),
        sa.Column("chunk_ids_json", sa.Text(), nullable=False),
        sa.Column("state", sa.String(24), nullable=False, server_default="pending"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_knowledge_vector_publication_intents_job_id", "knowledge_vector_publication_intents", ["job_id"])
    op.create_index("ix_knowledge_vector_publication_intents_state", "knowledge_vector_publication_intents", ["state"])


def downgrade():
    op.drop_index("ix_knowledge_vector_publication_intents_state", table_name="knowledge_vector_publication_intents")
    op.drop_index("ix_knowledge_vector_publication_intents_job_id", table_name="knowledge_vector_publication_intents")
    op.drop_table("knowledge_vector_publication_intents")
