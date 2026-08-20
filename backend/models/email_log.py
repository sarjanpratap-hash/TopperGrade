"""
backend/models/email_log.py

SQLAlchemy 2.0 ORM model for the `email_logs` table.

Design decisions
----------------
* String UUID primary keys for SQLite compatibility.
* Enum values stored as plain strings.
* All timestamps are timezone-aware UTC.
"""

import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from database.config import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class EmailStatus(str, Enum):
    PENDING  = "pending"
    SENT     = "sent"
    FAILED   = "failed"
    RETRYING = "retrying"


class EmailProvider(str, Enum):
    RESEND = "resend"
    SMTP   = "smtp"


class EmailLog(Base):
    """Tracks every outbound email dispatched by the email system."""

    __tablename__ = "email_logs"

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
            name="fk_email_logs_user_id",
        ),
        nullable=True,
        index=True,
    )

    recipient_name: Mapped[str] = mapped_column(sa.String(150), nullable=False)
    recipient_email: Mapped[str] = mapped_column(sa.String(320), nullable=False, index=True)
    exam_name: Mapped[str] = mapped_column(sa.String(200), nullable=False)
    subject_line: Mapped[str] = mapped_column(sa.String(400), nullable=False)

    result_data: Mapped[Optional[dict[str, Any]]] = mapped_column(
        sa.JSON, nullable=True,
    )

    status: Mapped[str] = mapped_column(
        sa.String(20),
        nullable=False,
        default=EmailStatus.PENDING.value,
        server_default="pending",
        index=True,
    )

    provider: Mapped[Optional[str]] = mapped_column(
        sa.String(20), nullable=True,
    )

    provider_msg_id: Mapped[Optional[str]] = mapped_column(
        sa.String(255), nullable=True,
    )

    retry_count: Mapped[int] = mapped_column(
        sa.SmallInteger, nullable=False, default=0, server_default="0",
    )

    max_retries: Mapped[int] = mapped_column(
        sa.SmallInteger, nullable=False, default=3, server_default="3",
    )

    next_retry_at: Mapped[Optional[datetime]] = mapped_column(
        sa.TIMESTAMP(timezone=True), nullable=True,
    )

    error_message: Mapped[Optional[str]] = mapped_column(sa.Text, nullable=True)

    has_pdf_attachment: Mapped[bool] = mapped_column(
        sa.Boolean, nullable=False, default=False, server_default=sa.false(),
    )

    queued_at: Mapped[datetime] = mapped_column(
        sa.TIMESTAMP(timezone=True), nullable=False,
        default=_utcnow, server_default=sa.text("CURRENT_TIMESTAMP"),
    )

    sent_at: Mapped[Optional[datetime]] = mapped_column(
        sa.TIMESTAMP(timezone=True), nullable=True,
    )

    updated_at: Mapped[datetime] = mapped_column(
        sa.TIMESTAMP(timezone=True), nullable=False,
        default=_utcnow, server_default=sa.text("CURRENT_TIMESTAMP"),
        onupdate=_utcnow,
    )

    __table_args__ = (
        sa.Index("ix_email_logs_status_queued", "status", "queued_at"),
        sa.Index("ix_email_logs_user_exam", "user_id", "exam_name"),
        sa.CheckConstraint("retry_count >= 0", name="ck_email_logs_retry_count_gte_0"),
        sa.CheckConstraint(
            "max_retries BETWEEN 0 AND 10",
            name="ck_email_logs_max_retries_range",
        ),
    )

    @property
    def is_terminal(self) -> bool:
        return self.status in (EmailStatus.SENT.value, EmailStatus.FAILED.value)

    @property
    def retries_remaining(self) -> int:
        return max(0, self.max_retries - self.retry_count)

    def __repr__(self) -> str:
        return (
            f"<EmailLog id={self.id} "
            f"to={self.recipient_email!r} "
            f"exam={self.exam_name!r} "
            f"status={self.status!r}>"
        )
