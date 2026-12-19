"""Persist idempotency receipts for manual understanding acceptance."""
from alembic import op
import sqlalchemy as sa

revision = "f3e9a712bd40"
down_revision = "c54a6d2938e1"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "knowledge_understanding_acceptances",
        sa.Column("request_id", sa.String(36), primary_key=True),
        sa.Column("request_hash", sa.String(64), nullable=False),
        sa.Column("entry_id", sa.Integer(), nullable=False),
        sa.Column("revision_id", sa.String(36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_knowledge_understanding_acceptances_entry_id", "knowledge_understanding_acceptances", ["entry_id"])


def downgrade():
    op.drop_index("ix_knowledge_understanding_acceptances_entry_id", table_name="knowledge_understanding_acceptances")
    op.drop_table("knowledge_understanding_acceptances")
