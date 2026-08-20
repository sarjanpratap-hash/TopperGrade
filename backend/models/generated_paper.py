"""
models/generated_paper.py

ORM models for the AI Exam Paper Generator (premium feature).
"""

from __future__ import annotations

import uuid
from datetime import date, datetime, timezone
from typing import Optional

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column, relationship

from database.config import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class GeneratedPaper(Base):
    """Teacher-owned exam paper generation project."""

    __tablename__ = "generated_papers"

    __table_args__ = (
        sa.Index("ix_generated_papers_teacher_id", "teacher_id"),
        sa.Index("ix_generated_papers_status", "status"),
    )

    id: Mapped[str] = mapped_column(sa.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    teacher_id: Mapped[str] = mapped_column(
        sa.String(36),
        sa.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )

    # Step 1 — exam details
    school_name: Mapped[Optional[str]] = mapped_column(sa.String(300), nullable=True)
    board: Mapped[str] = mapped_column(sa.String(50), nullable=False, default="CBSE")
    class_name: Mapped[str] = mapped_column(sa.String(100), nullable=False, default="")
    subject: Mapped[str] = mapped_column(sa.String(200), nullable=False, default="")
    exam_name: Mapped[str] = mapped_column(sa.String(300), nullable=False, default="Untitled Paper")
    exam_type: Mapped[str] = mapped_column(sa.String(50), nullable=False, default="Unit Test")
    academic_year: Mapped[str] = mapped_column(sa.String(20), nullable=False, default="")
    exam_date: Mapped[Optional[date]] = mapped_column(sa.Date, nullable=True)
    duration_minutes: Mapped[Optional[int]] = mapped_column(sa.Integer, nullable=True)
    max_marks: Mapped[float] = mapped_column(sa.Float, nullable=False, default=100.0)
    passing_marks: Mapped[Optional[float]] = mapped_column(sa.Float, nullable=True)
    language: Mapped[str] = mapped_column(sa.String(50), nullable=False, default="English")

    # Step 4 — blueprint (JSON blobs)
    difficulty_preset: Mapped[str] = mapped_column(sa.String(30), nullable=False, default="balanced")
    difficulty_custom: Mapped[Optional[str]] = mapped_column(sa.Text, nullable=True)
    bloom_distribution: Mapped[Optional[str]] = mapped_column(sa.Text, nullable=True)
    question_types: Mapped[Optional[str]] = mapped_column(sa.Text, nullable=True)

    # Step 5 — generation rules (JSON)
    generation_rules: Mapped[Optional[str]] = mapped_column(sa.Text, nullable=True)

    # Pipeline
    wizard_step: Mapped[int] = mapped_column(sa.Integer, nullable=False, default=1)
    status: Mapped[str] = mapped_column(sa.String(30), nullable=False, default="draft")
    syllabus_ready: Mapped[bool] = mapped_column(sa.Boolean, nullable=False, default=False)
    quality_score: Mapped[Optional[float]] = mapped_column(sa.Float, nullable=True)
    quality_report: Mapped[Optional[str]] = mapped_column(sa.Text, nullable=True)
    current_version: Mapped[int] = mapped_column(sa.Integer, nullable=False, default=1)
    linked_exam_id: Mapped[Optional[str]] = mapped_column(sa.String(36), nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        sa.TIMESTAMP(timezone=True), nullable=False, default=_utcnow,
    )
    updated_at: Mapped[datetime] = mapped_column(
        sa.TIMESTAMP(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow,
    )

    syllabus: Mapped[Optional["PaperSyllabus"]] = relationship(
        "PaperSyllabus", back_populates="paper", uselist=False, cascade="all, delete-orphan",
    )
    previous_papers: Mapped[list["PaperPreviousYear"]] = relationship(
        "PaperPreviousYear", back_populates="paper", cascade="all, delete-orphan",
    )
    questions: Mapped[list["GeneratedPaperQuestion"]] = relationship(
        "GeneratedPaperQuestion",
        back_populates="paper",
        cascade="all, delete-orphan",
        order_by="GeneratedPaperQuestion.sort_order",
    )
    versions: Mapped[list["GeneratedPaperVersion"]] = relationship(
        "GeneratedPaperVersion", back_populates="paper", cascade="all, delete-orphan",
    )


class PaperSyllabus(Base):
    """Latest syllabus upload — primary source for generation."""

    __tablename__ = "paper_syllabi"

    id: Mapped[str] = mapped_column(sa.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    paper_id: Mapped[str] = mapped_column(
        sa.String(36), sa.ForeignKey("generated_papers.id", ondelete="CASCADE"), nullable=False, unique=True,
    )
    original_filename: Mapped[str] = mapped_column(sa.String(500), nullable=False)
    file_path: Mapped[str] = mapped_column(sa.String(1000), nullable=False)
    file_type: Mapped[str] = mapped_column(sa.String(20), nullable=False, default="pdf")
    page_count: Mapped[int] = mapped_column(sa.Integer, nullable=False, default=1)
    ocr_text: Mapped[Optional[str]] = mapped_column(sa.Text, nullable=True)
    extracted_structure: Mapped[Optional[str]] = mapped_column(sa.Text, nullable=True)
    status: Mapped[str] = mapped_column(sa.String(20), nullable=False, default="pending")
    created_at: Mapped[datetime] = mapped_column(
        sa.TIMESTAMP(timezone=True), nullable=False, default=_utcnow,
    )

    paper: Mapped["GeneratedPaper"] = relationship("GeneratedPaper", back_populates="syllabus")


class PaperPreviousYear(Base):
    """Previous year paper — pattern reference only, never copied."""

    __tablename__ = "paper_previous_years"

    id: Mapped[str] = mapped_column(sa.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    paper_id: Mapped[str] = mapped_column(
        sa.String(36), sa.ForeignKey("generated_papers.id", ondelete="CASCADE"), nullable=False, index=True,
    )
    original_filename: Mapped[str] = mapped_column(sa.String(500), nullable=False)
    file_path: Mapped[str] = mapped_column(sa.String(1000), nullable=False)
    file_type: Mapped[str] = mapped_column(sa.String(20), nullable=False, default="pdf")
    page_count: Mapped[int] = mapped_column(sa.Integer, nullable=False, default=1)
    ocr_text: Mapped[Optional[str]] = mapped_column(sa.Text, nullable=True)
    pattern_analysis: Mapped[Optional[str]] = mapped_column(sa.Text, nullable=True)
    status: Mapped[str] = mapped_column(sa.String(20), nullable=False, default="pending")
    created_at: Mapped[datetime] = mapped_column(
        sa.TIMESTAMP(timezone=True), nullable=False, default=_utcnow,
    )

    paper: Mapped["GeneratedPaper"] = relationship("GeneratedPaper", back_populates="previous_papers")


class GeneratedPaperVersion(Base):
    """Version history snapshot."""

    __tablename__ = "generated_paper_versions"

    id: Mapped[str] = mapped_column(sa.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    paper_id: Mapped[str] = mapped_column(
        sa.String(36), sa.ForeignKey("generated_papers.id", ondelete="CASCADE"), nullable=False, index=True,
    )
    version_number: Mapped[int] = mapped_column(sa.Integer, nullable=False)
    label: Mapped[Optional[str]] = mapped_column(sa.String(200), nullable=True)
    snapshot: Mapped[str] = mapped_column(sa.Text, nullable=False, default="{}")
    created_at: Mapped[datetime] = mapped_column(
        sa.TIMESTAMP(timezone=True), nullable=False, default=_utcnow,
    )

    paper: Mapped["GeneratedPaper"] = relationship("GeneratedPaper", back_populates="versions")


class GeneratedPaperQuestion(Base):
    """One question in a generated paper."""

    __tablename__ = "generated_paper_questions"

    __table_args__ = (
        sa.Index("ix_gp_questions_paper_id", "paper_id"),
    )

    id: Mapped[str] = mapped_column(sa.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    paper_id: Mapped[str] = mapped_column(
        sa.String(36), sa.ForeignKey("generated_papers.id", ondelete="CASCADE"), nullable=False,
    )
    question_number: Mapped[int] = mapped_column(sa.Integer, nullable=False)
    section: Mapped[Optional[str]] = mapped_column(sa.String(100), nullable=True)
    question_type: Mapped[str] = mapped_column(sa.String(50), nullable=False, default="short_answer")
    question_text: Mapped[str] = mapped_column(sa.Text, nullable=False, default="")
    correct_answer: Mapped[Optional[str]] = mapped_column(sa.Text, nullable=True)
    model_answer: Mapped[Optional[str]] = mapped_column(sa.Text, nullable=True)
    marking_scheme: Mapped[Optional[str]] = mapped_column(sa.Text, nullable=True)
    keywords: Mapped[Optional[str]] = mapped_column(sa.Text, nullable=True)
    bloom_level: Mapped[Optional[str]] = mapped_column(sa.String(30), nullable=True)
    difficulty: Mapped[str] = mapped_column(sa.String(20), nullable=False, default="medium")
    unit: Mapped[Optional[str]] = mapped_column(sa.String(300), nullable=True)
    chapter: Mapped[Optional[str]] = mapped_column(sa.String(300), nullable=True)
    topic: Mapped[Optional[str]] = mapped_column(sa.String(300), nullable=True)
    max_marks: Mapped[float] = mapped_column(sa.Float, nullable=False, default=1.0)
    estimated_minutes: Mapped[Optional[float]] = mapped_column(sa.Float, nullable=True)
    sort_order: Mapped[int] = mapped_column(sa.Integer, nullable=False, default=0)
    version_number: Mapped[int] = mapped_column(sa.Integer, nullable=False, default=1)

    created_at: Mapped[datetime] = mapped_column(
        sa.TIMESTAMP(timezone=True), nullable=False, default=_utcnow,
    )
    updated_at: Mapped[datetime] = mapped_column(
        sa.TIMESTAMP(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow,
    )

    paper: Mapped["GeneratedPaper"] = relationship("GeneratedPaper", back_populates="questions")
