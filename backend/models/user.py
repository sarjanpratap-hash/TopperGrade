"""
backend/models/user.py

SQLAlchemy 2.0 ORM model for the `users` table.

Design decisions
----------------
* String UUID primary key generated in Python (uuid.uuid4()) for SQLite
  and PostgreSQL compatibility.
* hashed_password is nullable to support Google-only accounts that have
  no local password.
* google_id is nullable; enforce uniqueness at the application layer
  or via a partial index when using PostgreSQL.
* reset_password_token stores a hashed version of the one-time token;
  the raw token is only ever emailed to the user.
* refresh_token_hash stores a bcrypt hash of the most-recent refresh
  token for single-session revocation.  For multi-device support, replace
  this with a separate refresh_tokens table.
* All timestamps are timezone-aware UTC — never naive.
* updated_at is managed at the ORM level via onupdate=_utcnow.
"""

import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Optional

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from database.config import Base


# ─── Helpers ──────────────────────────────────────────────────────────────────


def _utcnow() -> datetime:
    """Return the current UTC datetime (timezone-aware). Used as ORM default."""
    return datetime.now(timezone.utc)


# ─── Enum ─────────────────────────────────────────────────────────────────────


class UserRole(str, Enum):
    """
    Access-control roles available in TopperGrade.

    Application-level enum used by Pydantic schemas and services.
    Persisted in the database as a plain string column.
    """

    TEACHER = "teacher"
    STUDENT = "student"
    ADMIN   = "admin"


# ─── Model ────────────────────────────────────────────────────────────────────


class User(Base):
    """
    Represents a registered user in the TopperGrade system.

    Every row maps to exactly one account, regardless of whether the
    account was created via email/password signup or Google OAuth.
    """

    __tablename__ = "users"

    # ── Primary key ───────────────────────────────────────────────────────────

    id: Mapped[str] = mapped_column(
        sa.String(36),
        primary_key=True,
        default=lambda: str(uuid.uuid4()),
    )

    # ── Profile ───────────────────────────────────────────────────────────────

    name: Mapped[str] = mapped_column(
        sa.String(100),
        nullable=False,
        comment="Full display name of the user.",
    )

    email: Mapped[str] = mapped_column(
        sa.String(255),
        unique=True,
        nullable=False,
        index=True,
        comment="Unique, lowercase email address — primary login identifier.",
    )

    hashed_password: Mapped[Optional[str]] = mapped_column(
        sa.String(255),
        nullable=True,
        comment=(
            "bcrypt hash of the user's password. "
            "NULL for accounts created exclusively via Google OAuth."
        ),
    )

    # ── Role ──────────────────────────────────────────────────────────────────

    role: Mapped[str] = mapped_column(
        sa.String(20),
        nullable=False,
    )

    # ── Google OAuth ──────────────────────────────────────────────────────────

    google_id: Mapped[Optional[str]] = mapped_column(
        sa.String(255),
        nullable=True,
        comment=(
            "Google OAuth subject ID (sub claim from the ID token). "
            "NULL for email/password-only accounts."
        ),
    )

    # ── Account state ─────────────────────────────────────────────────────────

    is_active: Mapped[bool] = mapped_column(
        sa.Boolean,
        nullable=False,
        default=True,
        server_default=sa.true(),
        comment=(
            "Soft-disable flag. False blocks login without deleting data. "
            "Set to False instead of DELETE for GDPR audit-trail compliance."
        ),
    )

    is_verified: Mapped[bool] = mapped_column(
        sa.Boolean,
        nullable=False,
        default=False,
        server_default=sa.false(),
        comment="True after the user confirms their email address.",
    )

    # ── Password reset ────────────────────────────────────────────────────────

    reset_password_token: Mapped[Optional[str]] = mapped_column(
        sa.String(255),
        nullable=True,
        comment=(
            "SHA-256 hex-digest of the one-time reset token emailed to the user. "
            "The raw token is NEVER stored — only its hash."
        ),
    )

    reset_password_expires_at: Mapped[Optional[datetime]] = mapped_column(
        sa.TIMESTAMP(timezone=True),
        nullable=True,
        comment="UTC expiry for the password-reset token (typically now + 1 hour).",
    )

    # ── Refresh token ─────────────────────────────────────────────────────────

    refresh_token_hash: Mapped[Optional[str]] = mapped_column(
        sa.String(255),
        nullable=True,
        comment=(
            "bcrypt hash of the most-recent refresh token. "
            "Used for single-session revocation on logout or token rotation. "
            "Replace with a separate refresh_tokens table for multi-device support."
        ),
    )

    # ── Timestamps ────────────────────────────────────────────────────────────

    created_at: Mapped[datetime] = mapped_column(
        sa.TIMESTAMP(timezone=True),
        nullable=False,
        default=_utcnow,
        server_default=sa.text("CURRENT_TIMESTAMP"),
        comment="UTC timestamp when the account was first created.",
    )

    updated_at: Mapped[datetime] = mapped_column(
        sa.TIMESTAMP(timezone=True),
        nullable=False,
        default=_utcnow,
        server_default=sa.text("CURRENT_TIMESTAMP"),
        onupdate=_utcnow,
        comment=(
            "UTC timestamp of the last ORM-level update. "
            "Managed by SQLAlchemy onupdate hook — not a DB trigger."
        ),
    )

    # ── Dunder methods ────────────────────────────────────────────────────────

    def __repr__(self) -> str:
        return (
            f"<User "
            f"id={str(self.id)[:8]}… "
            f"email={self.email!r} "
            f"role={self.role!r} "
            f"active={self.is_active}"
            f">"
        )

    # ── Computed properties ───────────────────────────────────────────────────

    @property
    def has_local_password(self) -> bool:
        """True when the account has an email/password credential."""
        return self.hashed_password is not None

    @property
    def is_google_account(self) -> bool:
        """True when the account was created exclusively via Google OAuth."""
        return self.google_id is not None and self.hashed_password is None

    @property
    def is_reset_token_valid(self) -> bool:
        """
        True when a reset token exists and has not yet expired.
        Call this before applying a password-reset request.
        """
        if self.reset_password_token is None:
            return False
        if self.reset_password_expires_at is None:
            return False
        return _utcnow() < self.reset_password_expires_at

    # ── Mutation helpers ──────────────────────────────────────────────────────

    def clear_reset_token(self) -> None:
        """
        Nullify both reset-token fields after a successful password change.
        Call this inside the same transaction as the password update so
        the token cannot be reused if the commit is later retried.
        """
        self.reset_password_token = None
        self.reset_password_expires_at = None

    def revoke_refresh_token(self) -> None:
        """
        Remove the stored refresh-token hash, effectively logging the user out.
        The next call to POST /auth/refresh will fail until a new token is issued.
        """
        self.refresh_token_hash = None
