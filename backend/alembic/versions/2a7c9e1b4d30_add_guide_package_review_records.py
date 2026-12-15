"""Persist append-only guide package review attestations."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "2a7c9e1b4d30"
down_revision: Union[str, None] = "c2a8e17f5b40"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "guide_package_review_records",
        sa.Column("record_id", sa.String(length=36), nullable=False),
        sa.Column("package_id", sa.String(length=100), nullable=False),
        sa.Column("fact_id", sa.String(length=100), nullable=False),
        sa.Column("binding_sha256", sa.String(length=64), nullable=False),
        sa.Column("reviewer", sa.String(length=100), nullable=False),
        sa.Column("decision", sa.String(length=20), nullable=False),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("previous_record_hash", sa.String(length=64), nullable=True),
        sa.Column("record_hash", sa.String(length=64), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoke_reason", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("record_id"),
        sa.UniqueConstraint("package_id", "record_hash", name="uq_guide_package_review_hash"),
    )
    op.create_index("ix_guide_package_review_records_package_id", "guide_package_review_records", ["package_id"])
    op.create_index("ix_guide_package_review_records_fact_id", "guide_package_review_records", ["fact_id"])


def downgrade() -> None:
    op.drop_index("ix_guide_package_review_records_fact_id", table_name="guide_package_review_records")
    op.drop_index("ix_guide_package_review_records_package_id", table_name="guide_package_review_records")
    op.drop_table("guide_package_review_records")
