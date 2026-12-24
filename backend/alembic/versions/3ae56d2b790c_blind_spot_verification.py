"""Record blind-spot publication targets and completed visitor answers."""

import sqlalchemy as sa
from alembic import op

revision = "3ae56d2b790c"
down_revision = "a806c1e7031a"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("knowledge_blind_spots", sa.Column("verification_version", sa.String(64)))
    op.add_column("knowledge_blind_spots", sa.Column("verification_after", sa.DateTime(timezone=True)))
    op.add_column("knowledge_blind_spots", sa.Column("verification_log_id", sa.Integer()))
    op.add_column("knowledge_blind_spots", sa.Column("verification_result", sa.String(32)))
    op.create_index("ix_knowledge_blind_spots_resolved_knowledge_id", "knowledge_blind_spots", ["resolved_knowledge_id"])
    op.add_column("chat_logs", sa.Column("answer_completion", sa.String(20)))
    op.add_column("chat_logs", sa.Column("answer_provider", sa.String(32)))
    op.add_column("chat_logs", sa.Column("answer_started_at", sa.DateTime(timezone=True)))


def downgrade() -> None:
    op.drop_column("chat_logs", "answer_started_at")
    op.drop_column("chat_logs", "answer_provider")
    op.drop_column("chat_logs", "answer_completion")
    op.drop_index("ix_knowledge_blind_spots_resolved_knowledge_id", table_name="knowledge_blind_spots")
    for name in ("verification_result", "verification_log_id", "verification_after", "verification_version"):
        op.drop_column("knowledge_blind_spots", name)
