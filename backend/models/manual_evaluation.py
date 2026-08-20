"""
models/manual_evaluation.py

SQLAlchemy ORM model for teacher-authored manual evaluations.

Architecture notes
------------------
* Linked to `answer_sheets` via CASCADE FK.
* `questions` JSON column schema (v2):
    [{
        "number":       int,
        "max_marks":    float,
        "awarded":      float,
        "feedback":     str,
        "teacher_notes": str,       # internal note, not shown to student
        "status":       str,        # "correct" | "partial" | "incorrect"
    }]
* Extended student / exam metadata stored directly on the row so exports
  never need to re-join any other table.
* `source` ("MANUAL" | "OCR" | "AI") keeps the model reusable by the pipeline.
"""

import uuid
from datetime import date, datetime, timezone
from typing import Optional

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from database.config import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)

def _today() -> date:
    return datetime.now(timezone.utc).date()


class ManualEvaluation(Base):
    """Stores teacher-authored manual evaluation of one answer sheet."""

    __tablename__ = "manual_evaluations"

    __table_args__ = (
        sa.Index("ix_manual_eval_sheet_id",  "sheet_id"),
        sa.Index("ix_manual_eval_teacher_id", "teacher_id"),
        sa.Index("ix_manual_eval_updated_at", "updated_at"),
    )

    id: Mapped[str] = mapped_column(
        sa.String(36), primary_key=True, default=lambda: str(uuid.uuid4())
    )

    sheet_id: Mapped[str] = mapped_column(
        sa.String(36),
        sa.ForeignKey("answer_sheets.id", ondelete="CASCADE", name="fk_manual_eval_sheet"),
        nullable=False,
        unique=True,
    )

    teacher_id: Mapped[Optional[str]] = mapped_column(
        sa.String(36),
        sa.ForeignKey("users.id", ondelete="SET NULL", name="fk_manual_eval_teacher"),
        nullable=True,
    )

    # ── Student information (all editable by teacher) ───────────────────────────
    student_name: Mapped[Optional[str]] = mapped_column(sa.String(200), nullable=True)
    roll_number:  Mapped[Optional[str]] = mapped_column(sa.String(60),  nullable=True)
    class_name:   Mapped[Optional[str]] = mapped_column(sa.String(100), nullable=True)
    section:      Mapped[Optional[str]] = mapped_column(sa.String(60),  nullable=True)
    subject:      Mapped[Optional[str]] = mapped_column(sa.String(200), nullable=True)
    exam_name:    Mapped[Optional[str]] = mapped_column(sa.String(300), nullable=True)
    teacher_name: Mapped[Optional[str]] = mapped_column(sa.String(200), nullable=True)
    teacher_email: Mapped[Optional[str]] = mapped_column(sa.String(320), nullable=True)
    student_email: Mapped[Optional[str]] = mapped_column(sa.String(320), nullable=True)

    # Link to exam answer key + AI evaluation job
    exam_id: Mapped[Optional[str]] = mapped_column(sa.String(36), nullable=True, index=True)
    evaluation_job_id: Mapped[Optional[str]] = mapped_column(
        sa.String(36), nullable=True, unique=True, index=True,
    )

    # evaluation_date is set by teacher; defaults to today
    evaluation_date: Mapped[Optional[date]] = mapped_column(
        sa.Date, nullable=True, default=_today
    )

    # ── Questions JSON array (see schema above) ──────────────────────────────────
    questions: Mapped[list] = mapped_column(
        sa.JSON, nullable=False, default=list, server_default="[]"
    )

    # ── Computed summary (denormalised for fast reads & export) ─────────────────
    total_awarded: Mapped[float] = mapped_column(sa.Float, nullable=False, default=0.0)
    total_max:     Mapped[float] = mapped_column(sa.Float, nullable=False, default=0.0)
    percentage:    Mapped[float] = mapped_column(sa.Float, nullable=False, default=0.0)
    grade:         Mapped[str]   = mapped_column(sa.String(5),  nullable=False, default="")
    pass_fail:     Mapped[str]   = mapped_column(sa.String(10), nullable=False, default="")

    # ── Status: "draft" | "saved" ────────────────────────────────────────────────
    status: Mapped[str] = mapped_column(
        sa.String(20), nullable=False, default="draft", server_default="draft"
    )

    notes: Mapped[Optional[str]] = mapped_column(sa.Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        sa.TIMESTAMP(timezone=True), nullable=False,
        default=_utcnow, server_default=sa.text("CURRENT_TIMESTAMP"),
    )
    updated_at: Mapped[datetime] = mapped_column(
        sa.TIMESTAMP(timezone=True), nullable=False,
        default=_utcnow, server_default=sa.text("CURRENT_TIMESTAMP"),
        onupdate=_utcnow,
    )

    def __repr__(self) -> str:
        return (
            f"<ManualEvaluation id={self.id[:8]}… "
            f"sheet={self.sheet_id[:8]}… "
            f"student={self.student_name!r} "
            f"grade={self.grade!r} status={self.status!r}>"
        )
