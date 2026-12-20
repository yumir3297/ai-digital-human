"""add Dynamic-Evolution RAG audit, policy, and release tables

Revision ID: e7d4a8b1c2f3
Revises: f3e9a712bd40
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "e7d4a8b1c2f3"
down_revision: Union[str, None] = "f3e9a712bd40"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("knowledge_state") as batch:
        batch.add_column(sa.Column("index_generation", sa.Integer(), nullable=False, server_default="1"))

    op.create_table(
        "rag_evolution_samples",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("chat_log_id", sa.Integer(), sa.ForeignKey("chat_logs.id", ondelete="SET NULL"), nullable=True),
        sa.Column("session_id", sa.String(length=100), nullable=False),
        sa.Column("raw_query", sa.Text(), nullable=False),
        sa.Column("normalized_query", sa.Text(), nullable=False),
        sa.Column("signal_type", sa.String(length=40), nullable=False, server_default="observed"),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="observed"),
        sa.Column("trigger_codes_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("scope_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("evidence_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("answer_snapshot", sa.Text(), nullable=False, server_default=""),
        sa.Column("hit_level", sa.String(length=60), nullable=False, server_default="rag"),
        sa.Column("guide_runtime_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("retrieval_runtime_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("knowledge_epoch", sa.Integer(), nullable=True),
        sa.Column("latency_ms", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("cost_micros", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("cache_hit", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("fallback_used", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("feedback_rating", sa.String(length=20), nullable=True),
        sa.Column("feedback_reason", sa.String(length=50), nullable=True),
        sa.Column("feedback_comment", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    for name, column in (
        ("chat_log_id", "chat_log_id"), ("session_id", "session_id"),
        ("normalized_query", "normalized_query"), ("signal_type", "signal_type"),
        ("status", "status"), ("knowledge_epoch", "knowledge_epoch"),
        ("feedback_rating", "feedback_rating"), ("created_at", "created_at"),
    ):
        op.create_index(f"ix_rag_evolution_samples_{name}", "rag_evolution_samples", [column])

    op.create_table(
        "rag_evolution_candidates",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("fingerprint", sa.String(length=64), nullable=False, unique=True),
        sa.Column("candidate_version", sa.String(length=40), nullable=False),
        sa.Column("kind", sa.String(length=40), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("proposal_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("source_sample_ids_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("base_policy_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("base_epoch", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("base_index_generation", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="draft"),
        sa.Column("evaluation_id", sa.String(length=36), nullable=True),
        sa.Column("reviewer", sa.String(length=120), nullable=True),
        sa.Column("review_note", sa.Text(), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("published_epoch", sa.Integer(), nullable=True),
        sa.Column("withdrawn_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    for table, columns in (
        ("rag_evolution_candidates", (("fingerprint", True), ("kind", False), ("status", False), ("evaluation_id", False), ("created_at", False))),
    ):
        for column, unique in columns:
            op.create_index(f"ix_rag_evolution_candidates_{column}", table, [column], unique=unique)

    op.create_table(
        "rag_evolution_evaluations",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("candidate_id", sa.String(length=36), sa.ForeignKey("rag_evolution_candidates.id", ondelete="CASCADE"), nullable=False),
        sa.Column("evaluator_version", sa.String(length=40), nullable=False),
        sa.Column("sample_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("baseline_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("optimized_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("metrics_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("passed", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_rag_evolution_evaluations_candidate_id", "rag_evolution_evaluations", ["candidate_id"])
    op.create_index("ix_rag_evolution_evaluations_passed", "rag_evolution_evaluations", ["passed"])
    op.create_table(
        "rag_evolution_policy",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("policy_key", sa.String(length=80), nullable=False, unique=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("rules_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("candidate_id", sa.String(length=36), nullable=True),
        sa.Column("knowledge_epoch", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("index_generation", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_rag_evolution_policy_candidate_id", "rag_evolution_policy", ["candidate_id"])
    op.execute(sa.text("INSERT INTO rag_evolution_policy (id, policy_key, version, rules_json, knowledge_epoch, index_generation) VALUES (1, 'default', 1, '{}', 1, 1)"))
    op.create_table(
        "rag_evolution_releases",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("candidate_id", sa.String(length=36), sa.ForeignKey("rag_evolution_candidates.id", ondelete="SET NULL"), nullable=True),
        sa.Column("release_type", sa.String(length=24), nullable=False, server_default="candidate"),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="pending_index"),
        sa.Column("policy_version", sa.Integer(), nullable=False),
        sa.Column("previous_policy_version", sa.Integer(), nullable=True),
        sa.Column("rules_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("previous_rules_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("index_refresh_state", sa.String(length=24), nullable=False, server_default="not_required"),
        sa.Column("knowledge_epoch", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("index_generation", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("published_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("activated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("rolled_back_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_rag_evolution_releases_candidate_id", "rag_evolution_releases", ["candidate_id"])
    op.create_index("ix_rag_evolution_releases_status", "rag_evolution_releases", ["status"])


def downgrade() -> None:
    for index, table in (("ix_rag_evolution_releases_status", "rag_evolution_releases"), ("ix_rag_evolution_releases_candidate_id", "rag_evolution_releases")):
        op.drop_index(index, table_name=table)
    op.drop_table("rag_evolution_releases")
    op.drop_index("ix_rag_evolution_policy_candidate_id", table_name="rag_evolution_policy")
    op.drop_table("rag_evolution_policy")
    for index in ("ix_rag_evolution_evaluations_passed", "ix_rag_evolution_evaluations_candidate_id"):
        op.drop_index(index, table_name="rag_evolution_evaluations")
    op.drop_table("rag_evolution_evaluations")
    for column in ("created_at", "evaluation_id", "status", "kind", "fingerprint"):
        op.drop_index(f"ix_rag_evolution_candidates_{column}", table_name="rag_evolution_candidates")
    op.drop_table("rag_evolution_candidates")
    for column in ("created_at", "feedback_rating", "knowledge_epoch", "status", "signal_type", "normalized_query", "session_id", "chat_log_id"):
        op.drop_index(f"ix_rag_evolution_samples_{column}", table_name="rag_evolution_samples")
    op.drop_table("rag_evolution_samples")
    with op.batch_alter_table("knowledge_state") as batch:
        batch.drop_column("index_generation")
