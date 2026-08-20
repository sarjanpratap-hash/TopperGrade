"""
backend/models/payment.py

SQLAlchemy 2.0 ORM model for payment transactions.

Design decisions
----------------
* All amounts are stored in the smallest currency unit (paise for INR).
* String UUID primary keys for SQLite compatibility.
* Enum values stored as plain strings.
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


class PaymentStatus(str, Enum):
    PENDING   = "pending"
    COMPLETED = "completed"
    FAILED    = "failed"
    REFUNDED  = "refunded"
    PARTIALLY_REFUNDED = "partially_refunded"


class PaymentGateway(str, Enum):
    RAZORPAY = "razorpay"
    STRIPE   = "stripe"
    MANUAL   = "manual"


class PaymentType(str, Enum):
    SUBSCRIPTION = "subscription"
    UPGRADE      = "upgrade"
    REFUND       = "refund"


class Payment(Base):
    """One payment transaction row."""

    __tablename__ = "payments"

    id: Mapped[str] = mapped_column(
        sa.String(36),
        primary_key=True,
        default=lambda: str(uuid.uuid4()),
    )

    user_id: Mapped[str] = mapped_column(
        sa.String(36),
        sa.ForeignKey("users.id", ondelete="RESTRICT", name="fk_payments_user_id"),
        nullable=False,
        index=True,
    )

    subscription_id: Mapped[Optional[str]] = mapped_column(
        sa.String(36),
        sa.ForeignKey(
            "user_subscriptions.id", ondelete="SET NULL",
            name="fk_payments_subscription_id",
        ),
        nullable=True,
        index=True,
    )

    parent_payment_id: Mapped[Optional[str]] = mapped_column(
        sa.String(36),
        sa.ForeignKey("payments.id", ondelete="SET NULL", name="fk_payments_parent_id"),
        nullable=True,
    )

    amount: Mapped[int] = mapped_column(sa.Integer, nullable=False)
    currency: Mapped[str] = mapped_column(sa.String(3), nullable=False, default="INR")
    tax_amount: Mapped[int] = mapped_column(sa.Integer, nullable=False, default=0)

    payment_type: Mapped[str] = mapped_column(
        sa.String(20),
        nullable=False,
        default=PaymentType.SUBSCRIPTION.value,
    )

    gateway: Mapped[str] = mapped_column(
        sa.String(20),
        nullable=False,
        default=PaymentGateway.RAZORPAY.value,
    )

    status: Mapped[str] = mapped_column(
        sa.String(30),
        nullable=False,
        default=PaymentStatus.PENDING.value,
        server_default="pending",
        index=True,
    )

    invoice_number: Mapped[Optional[str]] = mapped_column(
        sa.String(30), nullable=True, unique=True,
    )

    gateway_order_id: Mapped[Optional[str]] = mapped_column(
        sa.String(255), nullable=True, index=True,
    )

    gateway_payment_id: Mapped[Optional[str]] = mapped_column(
        sa.String(255), nullable=True, unique=True,
    )

    gateway_signature: Mapped[Optional[str]] = mapped_column(
        sa.String(512), nullable=True,
    )

    gateway_response: Mapped[Optional[dict]] = mapped_column(
        sa.JSON, nullable=True,
    )

    failure_reason: Mapped[Optional[str]] = mapped_column(
        sa.String(500), nullable=True,
    )

    initiated_at: Mapped[datetime] = mapped_column(
        sa.TIMESTAMP(timezone=True), nullable=False,
        default=_utcnow, server_default=sa.text("CURRENT_TIMESTAMP"),
    )

    paid_at: Mapped[Optional[datetime]] = mapped_column(
        sa.TIMESTAMP(timezone=True), nullable=True,
    )

    updated_at: Mapped[datetime] = mapped_column(
        sa.TIMESTAMP(timezone=True), nullable=False,
        default=_utcnow, server_default=sa.text("CURRENT_TIMESTAMP"),
        onupdate=_utcnow,
    )

    __table_args__ = (
        sa.Index("ix_payments_user_status", "user_id", "status"),
        sa.Index("ix_payments_gateway_order", "gateway", "gateway_order_id"),
        sa.CheckConstraint("amount > 0", name="ck_payments_amount_positive"),
        sa.CheckConstraint("tax_amount >= 0", name="ck_payments_tax_gte_0"),
    )

    @property
    def amount_display(self) -> str:
        rupees = self.amount / 100
        return f"₹{rupees:,.2f}"

    @property
    def is_successful(self) -> bool:
        return self.status == PaymentStatus.COMPLETED.value

    def __repr__(self) -> str:
        return (
            f"<Payment id={self.id} "
            f"amount={self.amount} "
            f"status={self.status!r} "
            f"invoice={self.invoice_number!r}>"
        )
