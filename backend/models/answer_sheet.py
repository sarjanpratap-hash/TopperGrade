"""
backend/models/answer_sheet.py

SQLAlchemy 2.0 ORM model for the `answer_sheets` table.

Design decisions
----------------
* String UUID primary keys for SQLite compatibility.
* Status values stored as plain strings.
* All timestamps are timezone-aware UTC.
"""

import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Optional

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from database.config import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class ProcessStatus(str, Enum):
    UPLOADED   = "uploaded"
    PROCESSING = "processing"
    COMPLETED  = "completed"
    FAILED     = "failed"


class AnswerSheet(Base):
    """Represents a single uploaded answer-sheet file in TopperGrade."""

    __tablename__ = "answer_sheets"

    __table_args__ = (
        sa.Index("ix_answer_sheets_user_id", "user_id"),
        sa.Index("ix_answer_sheets_ocr_status", "ocr_status"),
        sa.Index("ix_answer_sheets_grading_status", "grading_status"),
        sa.Index("ix_answer_sheets_created_at", "created_at"),
    )

    id: Mapped[str] = mapped_column(
        sa.String(36),
        primary_key=True,
        default=lambda: str(uuid.uuid4()),
    )

    user_id: Mapped[Optional[str]] = mapped_column(
        sa.String(36),
        sa.ForeignKey(
            "users.id",
            ondelete="SET NULL",
            name="fk_answer_sheets_user_id",
        ),
        nullable=True,
    )

    original_filename: Mapped[str] = mapped_column(sa.String(500), nullable=False)
    stored_filename: Mapped[str] = mapped_column(sa.String(255), nullable=False, unique=True)
    file_path: Mapped[str] = mapped_column(sa.String(1000), nullable=False)
    file_type: Mapped[str] = mapped_column(sa.String(100), nullable=False)
    file_size: Mapped[int] = mapped_column(sa.BigInteger, nullable=False)

    upload_status: Mapped[str] = mapped_column(
        sa.String(20),
        nullable=False,
        default=ProcessStatus.UPLOADED.value,
        server_default="uploaded",
    )

    ocr_status: Mapped[str] = mapped_column(
        sa.String(20),
        nullable=False,
        default=ProcessStatus.UPLOADED.value,
        server_default="uploaded",
    )

    grading_status: Mapped[str] = mapped_column(
        sa.String(20),
        nullable=False,
        default=ProcessStatus.UPLOADED.value,
        server_default="uploaded",
    )

    created_at: Mapped[datetime] = mapped_column(
        sa.TIMESTAMP(timezone=True),
        nullable=False,
        default=_utcnow,
        server_default=sa.text("CURRENT_TIMESTAMP"),
    )

    updated_at: Mapped[datetime] = mapped_column(
        sa.TIMESTAMP(timezone=True),
        nullable=False,
        default=_utcnow,
        server_default=sa.text("CURRENT_TIMESTAMP"),
        onupdate=_utcnow,
    )

    # First-page OCR student metadata: {student_name, roll_number, class_name, section, email, confidence, ...}
    extracted_student_info: Mapped[Optional[dict]] = mapped_column(
        sa.JSON, nullable=True,
    )

    def __repr__(self) -> str:
        return (
            f"<AnswerSheet "
            f"id={str(self.id)[:8]}… "
            f"user_id={str(self.user_id)[:8] if self.user_id else 'anon'}… "
            f"file={self.original_filename!r} "
            f"upload={self.upload_status!r} "
            f"ocr={self.ocr_status!r} "
            f"grade={self.grading_status!r}"
            f">"
        )

    @property
    def file_size_kb(self) -> float:
        return round(self.file_size / 1_024, 2)

    @property
    def file_size_mb(self) -> float:
        return round(self.file_size / (1_024 * 1_024), 2)

    @property
    def extension(self) -> str:
        parts = self.stored_filename.rsplit(".", 1)
        return parts[-1].lower() if len(parts) == 2 else ""

    @property
    def is_image(self) -> bool:
        return self.file_type.startswith("image/")

    @property
    def is_pdf(self) -> bool:
        return self.file_type == "application/pdf"

    @property
    def is_pipeline_complete(self) -> bool:
        return (
            self.ocr_status == ProcessStatus.COMPLETED.value
            and self.grading_status == ProcessStatus.COMPLETED.value
        )

    @property
    def has_pipeline_error(self) -> bool:
        failed = ProcessStatus.FAILED.value
        return failed in (self.upload_status, self.ocr_status, self.grading_status)
