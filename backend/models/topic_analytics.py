"""
models/topic_analytics.py

Per-question topic analytics and cumulative per-student topic statistics.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Optional

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from database.config import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class TopicQuestionResult(Base):
    """One graded question row linked to an evaluation (for recalc + trends)."""

    __tablename__ = "topic_question_results"

    __table_args__ = (
        sa.Index("ix_tqr_teacher_id", "teacher_id"),
        sa.Index("ix_tqr_student_key", "student_key"),
        sa.Index("ix_tqr_manual_eval_id", "manual_evaluation_id"),
        sa.Index("ix_tqr_topic", "topic"),
    )

    id: Mapped[str] = mapped_column(
        sa.String(36), primary_key=True, default=lambda: str(uuid.uuid4()),
    )
    teacher_id: Mapped[str] = mapped_column(sa.String(36), nullable=False)
    manual_evaluation_id: Mapped[Optional[str]] = mapped_column(sa.String(36), nullable=True, index=True)
    evaluation_job_id: Mapped[Optional[str]] = mapped_column(sa.String(36), nullable=True)
    sheet_id: Mapped[Optional[str]] = mapped_column(sa.String(36), nullable=True)

    student_key: Mapped[str] = mapped_column(sa.String(200), nullable=False)
    student_name: Mapped[Optional[str]] = mapped_column(sa.String(200), nullable=True)
    roll_number: Mapped[Optional[str]] = mapped_column(sa.String(60), nullable=True)

    exam_id: Mapped[Optional[str]] = mapped_column(sa.String(36), nullable=True)
    subject: Mapped[str] = mapped_column(sa.String(200), nullable=False, default="Unknown")
    chapter: Mapped[str] = mapped_column(sa.String(200), nullable=False, default="General")
    topic: Mapped[str] = mapped_column(sa.String(300), nullable=False, default="General")
    question_number: Mapped[int] = mapped_column(sa.Integer, nullable=False)

    awarded: Mapped[float] = mapped_column(sa.Float, nullable=False, default=0.0)
    max_marks: Mapped[float] = mapped_column(sa.Float, nullable=False, default=0.0)
    accuracy_pct: Mapped[float] = mapped_column(sa.Float, nullable=False, default=0.0)
    is_weak: Mapped[bool] = mapped_column(sa.Boolean, nullable=False, default=False)

    evaluated_at: Mapped[datetime] = mapped_column(
        sa.TIMESTAMP(timezone=True), nullable=False, default=_utcnow,
    )
    created_at: Mapped[datetime] = mapped_column(
        sa.TIMESTAMP(timezone=True), nullable=False, default=_utcnow,
    )


class StudentTopicStat(Base):
    """Cumulative weak-topic statistics per student per topic."""

    __tablename__ = "student_topic_stats"

    __table_args__ = (
        sa.UniqueConstraint(
            "teacher_id", "student_key", "subject", "chapter", "topic",
            name="uq_student_topic_stat",
        ),
        sa.Index("ix_sts_teacher_student", "teacher_id", "student_key"),
    )

    id: Mapped[str] = mapped_column(
        sa.String(36), primary_key=True, default=lambda: str(uuid.uuid4()),
    )
    teacher_id: Mapped[str] = mapped_column(sa.String(36), nullable=False)
    student_key: Mapped[str] = mapped_column(sa.String(200), nullable=False)
    student_name: Mapped[Optional[str]] = mapped_column(sa.String(200), nullable=True)
    roll_number: Mapped[Optional[str]] = mapped_column(sa.String(60), nullable=True)

    subject: Mapped[str] = mapped_column(sa.String(200), nullable=False, default="Unknown")
    chapter: Mapped[str] = mapped_column(sa.String(200), nullable=False, default="General")
    topic: Mapped[str] = mapped_column(sa.String(300), nullable=False, default="General")

    weak_count: Mapped[int] = mapped_column(sa.Integer, nullable=False, default=0)
    attempt_count: Mapped[int] = mapped_column(sa.Integer, nullable=False, default=0)
    total_awarded: Mapped[float] = mapped_column(sa.Float, nullable=False, default=0.0)
    total_max: Mapped[float] = mapped_column(sa.Float, nullable=False, default=0.0)
    accuracy_pct: Mapped[float] = mapped_column(sa.Float, nullable=False, default=0.0)
    previous_accuracy_pct: Mapped[Optional[float]] = mapped_column(sa.Float, nullable=True)
    improvement_delta: Mapped[float] = mapped_column(sa.Float, nullable=False, default=0.0)

    updated_at: Mapped[datetime] = mapped_column(
        sa.TIMESTAMP(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow,
    )
