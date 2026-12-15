"""Retain prototype guide conflict descriptions alongside their digest."""

from alembic import op
import sqlalchemy as sa

revision = "b7d4f2a91c60"
down_revision = "2a7c9e1b4d30"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("guide_package_review_records", sa.Column("conflict_description", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("guide_package_review_records", "conflict_description")
