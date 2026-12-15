from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, Index, String, Text, UniqueConstraint, func, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class GuidePackageReviewRecord(Base):
    """Append-only review attestation used by the guide-package use gate.

    The application exposes insertion and revocation through the review
    service, not arbitrary update/delete operations. ``record_hash`` and the
    per-package chain make accidental edits detectable; database permissions
    must still deny ordinary application users UPDATE/DELETE access.
    """

    __tablename__ = "guide_package_review_records"
    __table_args__ = (
        UniqueConstraint("package_id", "record_hash", name="uq_guide_package_review_hash"),
        # NULL is distinct under both SQLite and PostgreSQL; root uniqueness
        # therefore needs its own partial index.
        Index("uq_guide_review_root", "package_id", unique=True,
              sqlite_where=text("previous_record_hash IS NULL"),
              postgresql_where=text("previous_record_hash IS NULL")),
        Index("uq_guide_review_successor", "package_id", "previous_record_hash", unique=True),
    )

    record_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    package_id: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    fact_id: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    binding_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    reviewer: Mapped[str] = mapped_column(String(100), nullable=False)
    decision: Mapped[str] = mapped_column(String(20), nullable=False)
    conflict_description: Mapped[str | None] = mapped_column(Text, nullable=True)
    reviewed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    previous_record_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    record_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoke_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
