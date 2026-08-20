"""
backend/models/subscription.py

SQLAlchemy 2.0 ORM models for subscription plans and user subscriptions.

Design decisions
----------------
* String UUID primary keys for SQLite compatibility.
* Enum values stored as plain strings.
* One active subscription per user enforced at application layer.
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


class PlanTier(str, Enum):
    FREE       = "free"
    BASIC      = "basic"
    PRO        = "pro"
    ENTERPRISE = "enterprise"


class BillingInterval(str, Enum):
    MONTHLY = "monthly"
    ANNUAL  = "annual"


class SubscriptionStatus(str, Enum):
    ACTIVE    = "active"
    TRIALING  = "trialing"
    PAST_DUE  = "past_due"
    CANCELLED = "cancelled"
    EXPIRED   = "expired"


class SubscriptionPlan(Base):
    """Product catalogue row for one subscription plan."""

    __tablename__ = "subscription_plans"

    id: Mapped[str] = mapped_column(
        sa.String(36),
        primary_key=True,
        default=lambda: str(uuid.uuid4()),
    )

    tier: Mapped[str] = mapped_column(
        sa.String(20), nullable=False, unique=True,
    )

    name: Mapped[str] = mapped_column(sa.String(100), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(sa.Text, nullable=True)

    price_monthly: Mapped[int] = mapped_column(sa.Integer, nullable=False, default=0)
    price_annual: Mapped[int] = mapped_column(sa.Integer, nullable=False, default=0)
    currency: Mapped[str] = mapped_column(sa.String(3), nullable=False, default="INR")

    answer_sheets_per_month: Mapped[int] = mapped_column(sa.Integer, nullable=False, default=10)
    ocr_calls_per_month: Mapped[int] = mapped_column(sa.Integer, nullable=False, default=10)
    ai_grading_calls_per_month: Mapped[int] = mapped_column(sa.Integer, nullable=False, default=10)
    max_exams: Mapped[int] = mapped_column(sa.Integer, nullable=False, default=1)
    max_students_per_exam: Mapped[int] = mapped_column(sa.Integer, nullable=False, default=30)

    bulk_upload_enabled:   Mapped[bool] = mapped_column(sa.Boolean, nullable=False, default=False)
    export_enabled:        Mapped[bool] = mapped_column(sa.Boolean, nullable=False, default=False)
    analytics_enabled:     Mapped[bool] = mapped_column(sa.Boolean, nullable=False, default=False)
    email_results_enabled: Mapped[bool] = mapped_column(sa.Boolean, nullable=False, default=False)
    api_access_enabled:    Mapped[bool] = mapped_column(sa.Boolean, nullable=False, default=False)
    priority_support:      Mapped[bool] = mapped_column(sa.Boolean, nullable=False, default=False)

    is_active: Mapped[bool] = mapped_column(sa.Boolean, nullable=False, default=True)

    created_at: Mapped[datetime] = mapped_column(
        sa.TIMESTAMP(timezone=True), nullable=False,
        default=_utcnow, server_default=sa.text("CURRENT_TIMESTAMP"),
    )
    updated_at: Mapped[datetime] = mapped_column(
        sa.TIMESTAMP(timezone=True), nullable=False,
        default=_utcnow, server_default=sa.text("CURRENT_TIMESTAMP"),
        onupdate=_utcnow,
    )

    def price_display(self) -> str:
        if self.price_monthly == 0:
            return "Free"
        rupees = self.price_monthly / 100
        return f"₹{rupees:,.0f}/month"

    def __repr__(self) -> str:
        return f"<SubscriptionPlan tier={self.tier!r} price={self.price_monthly}>"


class UserSubscription(Base):
    """Active subscription linking one user to one plan."""

    __tablename__ = "user_subscriptions"

    id: Mapped[str] = mapped_column(
        sa.String(36),
        primary_key=True,
        default=lambda: str(uuid.uuid4()),
    )

    user_id: Mapped[str] = mapped_column(
        sa.String(36),
        sa.ForeignKey("users.id", ondelete="CASCADE", name="fk_user_subscriptions_user_id"),
        nullable=False,
        index=True,
    )

    plan_id: Mapped[str] = mapped_column(
        sa.String(36),
        sa.ForeignKey("subscription_plans.id", ondelete="RESTRICT", name="fk_user_subscriptions_plan_id"),
        nullable=False,
    )

    status: Mapped[str] = mapped_column(
        sa.String(20),
        nullable=False,
        default=SubscriptionStatus.ACTIVE.value,
        server_default="active",
        index=True,
    )

    billing_interval: Mapped[str] = mapped_column(
        sa.String(20),
        nullable=False,
        default=BillingInterval.MONTHLY.value,
    )

    billing_cycle_start: Mapped[datetime] = mapped_column(
        sa.TIMESTAMP(timezone=True), nullable=False, default=_utcnow,
    )
    billing_cycle_end: Mapped[datetime] = mapped_column(
        sa.TIMESTAMP(timezone=True), nullable=False,
    )

    answer_sheets_used:    Mapped[int] = mapped_column(sa.Integer, nullable=False, default=0)
    ocr_calls_used:        Mapped[int] = mapped_column(sa.Integer, nullable=False, default=0)
    ai_grading_calls_used: Mapped[int] = mapped_column(sa.Integer, nullable=False, default=0)

    cancelled_at:  Mapped[Optional[datetime]] = mapped_column(sa.TIMESTAMP(timezone=True), nullable=True)
    cancel_reason: Mapped[Optional[str]]      = mapped_column(sa.String(500), nullable=True)

    external_subscription_id: Mapped[Optional[str]] = mapped_column(sa.String(255), nullable=True)
    external_customer_id:     Mapped[Optional[str]] = mapped_column(sa.String(255), nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        sa.TIMESTAMP(timezone=True), nullable=False,
        default=_utcnow, server_default=sa.text("CURRENT_TIMESTAMP"),
    )
    updated_at: Mapped[datetime] = mapped_column(
        sa.TIMESTAMP(timezone=True), nullable=False,
        default=_utcnow, server_default=sa.text("CURRENT_TIMESTAMP"),
        onupdate=_utcnow,
    )

    __table_args__ = (
        sa.CheckConstraint("answer_sheets_used >= 0", name="ck_usub_sheets_gte_0"),
        sa.CheckConstraint("ocr_calls_used >= 0", name="ck_usub_ocr_gte_0"),
        sa.CheckConstraint("ai_grading_calls_used >= 0", name="ck_usub_ai_gte_0"),
    )

    @property
    def is_active(self) -> bool:
        return self.status in (
            SubscriptionStatus.ACTIVE.value,
            SubscriptionStatus.TRIALING.value,
        )

    def __repr__(self) -> str:
        return (
            f"<UserSubscription user={self.user_id} "
            f"plan={self.plan_id} status={self.status!r}>"
        )
