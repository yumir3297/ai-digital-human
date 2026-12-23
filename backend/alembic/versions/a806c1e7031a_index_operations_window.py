"""Index the operational reporting window."""

from alembic import op

revision = "a806c1e7031a"
down_revision = "f8a1b2c3d4e5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index("ix_chat_logs_created_at", "chat_logs", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_chat_logs_created_at", table_name="chat_logs")
