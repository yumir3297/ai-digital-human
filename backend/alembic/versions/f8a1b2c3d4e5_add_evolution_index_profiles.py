"""Track the chunking profile used by the active vector index.

Revision ID: f8a1b2c3d4e5
Revises: e7d4a8b1c2f3
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "f8a1b2c3d4e5"
down_revision: Union[str, None] = "e7d4a8b1c2f3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("knowledge_state") as batch:
        batch.add_column(sa.Column("index_profile", sa.String(length=40), nullable=False, server_default="current"))
    with op.batch_alter_table("rag_evolution_releases") as batch:
        batch.add_column(sa.Column("index_profile", sa.String(length=40), nullable=False, server_default="current"))
        batch.add_column(sa.Column("previous_index_profile", sa.String(length=40), nullable=False, server_default="current"))


def downgrade() -> None:
    with op.batch_alter_table("rag_evolution_releases") as batch:
        batch.drop_column("previous_index_profile")
        batch.drop_column("index_profile")
    with op.batch_alter_table("knowledge_state") as batch:
        batch.drop_column("index_profile")
