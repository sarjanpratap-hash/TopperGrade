"""
models/exam.py

SQLAlchemy 2.0 ORM models for Exam Management.

Tables
------
exams          — one row per exam created by a teacher
exam_questions — one row per question belonging to an exam

Pipeline stages (stored in Exam.pipeline_stage)
---------------
  draft               — just created, nothing uploaded yet
  question_paper_uploaded — question paper PDF uploaded
  pdf_uploaded        — answer key PDF uploaded
  ocr_complete        — OCR text extracted (legacy)
  questions_extracted — question stems extracted from paper
  answers_extracted   — expected answers mapped from answer key
  ready               — teacher has reviewed and marked as ready
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Optional

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column, relationship

from database.config import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Exam(Base):
    """One exam created by a teacher, optionally with an uploaded answer key."""

    __tablename__ = "exams"

    __table_args__ = (
        sa.Index("ix_exams_teacher_id",  "teacher_id"),
        sa.Index("ix_exams_created_at",  "created_at"),
        sa.Index("ix_exams_subject",     "subject"),
    )

    id: Mapped[str] = mapped_column(
        sa.String(36), primary_key=True,
        default=lambda: str(uuid.uuid4()),
    )

    teacher_id: Mapped[Optional[str]] = mapped_column(
        sa.String(36),
        sa.ForeignKey("users.id", ondelete="CASCADE", name="fk_exams_teacher_id"),
        nullable=False,
    )

    exam_name:     Mapped[str]           = mapped_column(sa.String(300), nullable=False)
    subject:       Mapped[str]           = mapped_column(sa.String(200), nullable=False)
    class_name:    Mapped[str]           = mapped_column(sa.String(100), nullable=False)
    total_marks:   Mapped[float]         = mapped_column(sa.Float,       nullable=False, default=100.0)
    academic_year: Mapped[str]           = mapped_column(sa.String(20),  nullable=False, default="")
    instructions:  Mapped[Optional[str]] = mapped_column(sa.Text,        nullable=True)

    # Lifecycle status (user-visible label shown in the exam list)
    # "draft"    — not yet ready for use
    # "active"   — answer key set, questions configured
    # "ready"    — teacher confirmed: ready for AI evaluation
    # "archived" — retired exam
    status: Mapped[str] = mapped_column(
        sa.String(20), nullable=False, default="draft", server_default="draft"
    )

    # Answer key PDF
    answer_key_original: Mapped[Optional[str]] = mapped_column(sa.String(500),  nullable=True)
    answer_key_stored:   Mapped[Optional[str]] = mapped_column(sa.String(500),  nullable=True, unique=True)
    answer_key_path:     Mapped[Optional[str]] = mapped_column(sa.String(1000), nullable=True)
    answer_key_size:     Mapped[Optional[int]] = mapped_column(sa.BigInteger,   nullable=True)
    answer_key_pages:    Mapped[Optional[int]] = mapped_column(sa.Integer,      nullable=True)

    # Question paper PDF (stems extracted before answer-key mapping)
    question_paper_original: Mapped[Optional[str]] = mapped_column(sa.String(500),  nullable=True)
    question_paper_path:     Mapped[Optional[str]] = mapped_column(sa.String(1000), nullable=True)
    question_paper_pages:    Mapped[Optional[int]] = mapped_column(sa.Integer,      nullable=True)

    # OCR pipeline
    # ocr_status values: "pending" | "running" | "completed" | "failed"
    ocr_status: Mapped[str] = mapped_column(
        sa.String(20), nullable=False, default="pending", server_default="pending"
    )
    ocr_text: Mapped[Optional[str]] = mapped_column(sa.Text, nullable=True)

    # pipeline_stage tracks which AI-ready milestone has been reached:
    # "draft" | "pdf_uploaded" | "ocr_complete" | "questions_extracted" | "ready"
    pipeline_stage: Mapped[str] = mapped_column(
        sa.String(30), nullable=False, default="draft", server_default="draft"
    )

    created_at: Mapped[datetime] = mapped_column(
        sa.TIMESTAMP(timezone=True), nullable=False,
        default=_utcnow, server_default=sa.text("CURRENT_TIMESTAMP"),
    )
    updated_at: Mapped[datetime] = mapped_column(
        sa.TIMESTAMP(timezone=True), nullable=False,
        default=_utcnow, server_default=sa.text("CURRENT_TIMESTAMP"),
        onupdate=_utcnow,
    )

    # Relationship — cascade delete questions when exam is deleted
    questions: Mapped[list["ExamQuestion"]] = relationship(
        "ExamQuestion",
        back_populates="exam",
        cascade="all, delete-orphan",
        order_by="ExamQuestion.question_number",
    )

    def __repr__(self) -> str:
        return (
            f"<Exam id={self.id[:8]}… name={self.exam_name!r} "
            f"status={self.status!r} stage={self.pipeline_stage!r}>"
        )

    @property
    def has_answer_key(self) -> bool:
        return bool(self.answer_key_path)

    @property
    def has_question_paper(self) -> bool:
        return bool(self.question_paper_path)

    @property
    def question_count(self) -> int:
        return len(self.questions)


class ExamQuestion(Base):
    """
    One question belonging to an exam.

    Stores the correct answer, marks, and AI-grading hints
    (keywords, difficulty, teacher notes, PDF page number).
    """

    __tablename__ = "exam_questions"

    __table_args__ = (
        sa.Index("ix_exam_questions_exam_id", "exam_id"),
        sa.UniqueConstraint("exam_id", "question_number", name="uq_exam_question_number"),
    )

    id: Mapped[str] = mapped_column(
        sa.String(36), primary_key=True,
        default=lambda: str(uuid.uuid4()),
    )

    exam_id: Mapped[str] = mapped_column(
        sa.String(36),
        sa.ForeignKey("exams.id", ondelete="CASCADE", name="fk_exam_questions_exam_id"),
        nullable=False,
    )

    question_number: Mapped[int]           = mapped_column(sa.Integer,     nullable=False)
    question_text:   Mapped[Optional[str]] = mapped_column(sa.Text,         nullable=True)
    correct_answer:  Mapped[str]           = mapped_column(sa.String(2000), nullable=False, default="")
    max_marks:       Mapped[float]         = mapped_column(sa.Float,        nullable=False, default=1.0)
    notes:           Mapped[Optional[str]] = mapped_column(sa.Text,         nullable=True)

    # AI-grading fields
    # keywords: JSON array stored as TEXT, e.g. '["newton","force","acceleration"]'
    keywords:       Mapped[Optional[str]] = mapped_column(sa.Text,        nullable=True)
    # difficulty: "easy" | "medium" | "hard"
    difficulty:     Mapped[str]           = mapped_column(sa.String(10),  nullable=False, default="medium", server_default="medium")
    teacher_notes:  Mapped[Optional[str]] = mapped_column(sa.Text,        nullable=True)
    # PDF page where this question appears (1-based); used for viewer navigation
    page_number:    Mapped[Optional[int]] = mapped_column(sa.Integer,     nullable=True)
    # Topic analytics taxonomy
    topic:          Mapped[Optional[str]] = mapped_column(sa.String(300), nullable=True)
    chapter:        Mapped[Optional[str]] = mapped_column(sa.String(300), nullable=True)
    # OCR confidence score 0–100; null = not from OCR (manually created)
    ocr_confidence: Mapped[Optional[float]] = mapped_column(sa.Float,    nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        sa.TIMESTAMP(timezone=True), nullable=False,
        default=_utcnow, server_default=sa.text("CURRENT_TIMESTAMP"),
    )
    updated_at: Mapped[datetime] = mapped_column(
        sa.TIMESTAMP(timezone=True), nullable=False,
        default=_utcnow, server_default=sa.text("CURRENT_TIMESTAMP"),
        onupdate=_utcnow,
    )

    exam: Mapped["Exam"] = relationship("Exam", back_populates="questions")

    def __repr__(self) -> str:
        return (
            f"<ExamQuestion exam={self.exam_id[:8]}… "
            f"q={self.question_number} marks={self.max_marks} diff={self.difficulty!r}>"
        )
