"""
backend/models/evaluation_job.py

SQLAlchemy ORM model for the AI Evaluation Pipeline.

EvaluationJob links an uploaded student answer-sheet PDF to a specific
Exam (and its answer key questions) for mock / real AI grading.

Pipeline stages
---------------
uploaded -> ocr_processing -> ocr_complete -> ai_evaluating
         -> ready_for_review -> completed
                            (any step) -> failed
"""

import uuid
from datetime import datetime
from typing import Optional

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from database.config import Base


class EvaluationJob(Base):
    __tablename__ = "evaluation_jobs"

    id: Mapped[str] = mapped_column(
        sa.String(36), primary_key=True,
        default=lambda: str(uuid.uuid4()),
    )
    # Owning teacher — kept as plain string (no FK enforcement for SQLite safety)
    teacher_id: Mapped[str] = mapped_column(sa.String(36), nullable=False, index=True)
    # Linked exam (answer key source)
    exam_id:    Mapped[str] = mapped_column(sa.String(36), nullable=False, index=True)

    # ── Manual evaluation link (shared PDF + metadata source of truth) ────────
    manual_evaluation_id: Mapped[Optional[str]] = mapped_column(
        sa.String(36), nullable=True, unique=True, index=True,
    )
    sheet_id: Mapped[Optional[str]] = mapped_column(
        sa.String(36), nullable=True, index=True,
    )
    subject: Mapped[Optional[str]] = mapped_column(sa.String(200), nullable=True)

    # ── Student info (editable by teacher after review) ────────────────────────
    student_name:    Mapped[Optional[str]] = mapped_column(sa.String(255), nullable=True)
    student_roll:    Mapped[Optional[str]] = mapped_column(sa.String(100), nullable=True)
    student_class:   Mapped[Optional[str]] = mapped_column(sa.String(100), nullable=True)
    student_section: Mapped[Optional[str]] = mapped_column(sa.String(100), nullable=True)

    # ── Uploaded file ──────────────────────────────────────────────────────────
    # Relative path from the uploads root, e.g. "eval_sheets/abc123.pdf"
    uploaded_pdf:      Mapped[str]           = mapped_column(sa.String(500), nullable=False)
    original_filename: Mapped[Optional[str]] = mapped_column(sa.String(255), nullable=True)

    # ── OCR output ─────────────────────────────────────────────────────────────
    extracted_text: Mapped[Optional[str]] = mapped_column(sa.Text, nullable=True)

    # ── AI evaluation results ──────────────────────────────────────────────────
    # JSON: list[{ question_number, max_marks, awarded_marks,
    #              correct_answer, student_answer, feedback, confidence }]
    question_results: Mapped[Optional[str]] = mapped_column(sa.Text, nullable=True)

    # Aggregate marks
    total_marks: Mapped[Optional[float]] = mapped_column(sa.Float, nullable=True)
    max_marks:   Mapped[Optional[float]] = mapped_column(sa.Float, nullable=True)
    percentage:  Mapped[Optional[float]] = mapped_column(sa.Float, nullable=True)
    grade:       Mapped[Optional[str]]   = mapped_column(sa.String(5),  nullable=True)
    pass_fail:   Mapped[Optional[str]]   = mapped_column(sa.String(10), nullable=True)

    # ── Pipeline status ────────────────────────────────────────────────────────
    status:        Mapped[str]           = mapped_column(
        sa.String(30), nullable=False, default="uploaded",
    )
    error_message: Mapped[Optional[str]] = mapped_column(sa.Text, nullable=True)

    # ── Timestamps ─────────────────────────────────────────────────────────────
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime, nullable=False, default=datetime.utcnow,
    )
    updated_at: Mapped[datetime] = mapped_column(
        sa.DateTime, nullable=False,
        default=datetime.utcnow, onupdate=datetime.utcnow,
    )
