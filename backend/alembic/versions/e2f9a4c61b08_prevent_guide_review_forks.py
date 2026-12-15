"""Reject forks in prototype guide review chains.

Existing forks must be investigated before upgrade; do not delete audit rows
automatically. This does not establish a trusted audit anchor.
"""
from alembic import op
import sqlalchemy as sa

revision = "e2f9a4c61b08"
down_revision = "b7d4f2a91c60"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index("uq_guide_review_root", "guide_package_review_records", ["package_id"],
                    unique=True, sqlite_where=sa.text("previous_record_hash IS NULL"),
                    postgresql_where=sa.text("previous_record_hash IS NULL"))
    op.create_index("uq_guide_review_successor", "guide_package_review_records",
                    ["package_id", "previous_record_hash"], unique=True)


def downgrade() -> None:
    op.drop_index("uq_guide_review_successor", table_name="guide_package_review_records")
    op.drop_index("uq_guide_review_root", table_name="guide_package_review_records")
