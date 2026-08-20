"""
backend/schemas/subscription.py

Pydantic v2 schemas for the Subscription module.

Groups
------
  1. Enums        – mirrors model enums for API surface
  2. Plan         – PlanResponse, PlanListResponse
  3. Subscription – CreateSubscriptionRequest, SubscriptionResponse,
                    SubscriptionDetailResponse, CancelSubscriptionRequest
  4. Admin        – AdminSubscriptionRow, SubscriptionListResponse (paginated)
  5. Usage        – UsageSummary  (current billing period counters)
"""

import uuid
from datetime import datetime
from enum import Enum
from typing import Annotated, Optional

from pydantic import BaseModel, ConfigDict, Field


# ─── Base ─────────────────────────────────────────────────────────────────────

class _Base(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        populate_by_name=True,
        str_strip_whitespace=True,
    )


# ═══════════════════════════════════════════════════════════════════════════════
# ENUMS (re-exported from model layer for API schemas)
# ═══════════════════════════════════════════════════════════════════════════════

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


# ═══════════════════════════════════════════════════════════════════════════════
# PLAN
# ═══════════════════════════════════════════════════════════════════════════════

class PlanFeatures(_Base):
    """Feature flags and limits bundled for display."""
    answer_sheets_per_month:    int
    ocr_calls_per_month:        int
    ai_grading_calls_per_month: int
    max_exams:                  int
    max_students_per_exam:      int
    bulk_upload_enabled:        bool
    export_enabled:             bool
    analytics_enabled:          bool
    email_results_enabled:      bool
    api_access_enabled:         bool
    priority_support:           bool


class PlanResponse(_Base):
    """
    Single subscription plan as returned by GET /subscription/plans.
    """
    id:              uuid.UUID
    tier:            PlanTier
    name:            str
    description:     Optional[str]
    price_monthly:   int            # paise
    price_annual:    int            # paise
    currency:        str
    price_display:   str            # "₹499/month" or "Free"
    features:        PlanFeatures
    is_active:       bool


class PlanListResponse(_Base):
    plans: list[PlanResponse]


# ═══════════════════════════════════════════════════════════════════════════════
# SUBSCRIPTION — REQUEST
# ═══════════════════════════════════════════════════════════════════════════════

class CreateSubscriptionRequest(_Base):
    """
    Payload for POST /subscription/create.

    For the Free plan no payment details are required.
    For paid plans the frontend first creates a Razorpay order via the
    payment endpoint, then calls this endpoint with the gateway IDs.
    """
    plan_tier:        PlanTier
    billing_interval: BillingInterval = BillingInterval.MONTHLY

    # Optional — supplied after completing the payment gateway flow
    gateway_order_id:   Optional[str] = None
    gateway_payment_id: Optional[str] = None
    gateway_signature:  Optional[str] = None


class CancelSubscriptionRequest(_Base):
    reason: Annotated[
        Optional[str],
        Field(default=None, max_length=500, description="Optional cancellation reason."),
    ]
    cancel_immediately: bool = Field(
        default=False,
        description=(
            "True = cancel right now; "
            "False = cancel at end of current billing cycle."
        ),
    )


# ═══════════════════════════════════════════════════════════════════════════════
# SUBSCRIPTION — RESPONSE
# ═══════════════════════════════════════════════════════════════════════════════

class UsageSummary(_Base):
    """Current-period usage counters."""
    answer_sheets_used:        int
    answer_sheets_limit:       int    # -1 = unlimited
    ocr_calls_used:            int
    ocr_calls_limit:           int
    ai_grading_calls_used:     int
    ai_grading_calls_limit:    int
    billing_cycle_start:       datetime
    billing_cycle_end:         datetime
    days_remaining:            int


class SubscriptionResponse(_Base):
    """Compact subscription row for list views."""
    id:               uuid.UUID
    user_id:          uuid.UUID
    plan_tier:        PlanTier
    plan_name:        str
    status:           SubscriptionStatus
    billing_interval: BillingInterval
    billing_cycle_end: datetime
    created_at:       datetime


class SubscriptionDetailResponse(_Base):
    """Full subscription detail including usage and plan features."""
    id:               uuid.UUID
    user_id:          uuid.UUID
    plan:             PlanResponse
    status:           SubscriptionStatus
    billing_interval: BillingInterval
    billing_cycle_start: datetime
    billing_cycle_end:   datetime
    cancelled_at:     Optional[datetime]
    cancel_reason:    Optional[str]
    external_subscription_id: Optional[str]
    usage:            UsageSummary
    created_at:       datetime
    updated_at:       datetime


class SubscriptionCreateResponse(_Base):
    message:       str = "Subscription created successfully."
    subscription:  SubscriptionDetailResponse


class SubscriptionCancelResponse(_Base):
    message:      str
    cancelled_at: Optional[datetime]
    effective_at: Optional[datetime]   # when the cancellation takes effect


# ═══════════════════════════════════════════════════════════════════════════════
# ADMIN
# ═══════════════════════════════════════════════════════════════════════════════

class AdminSubscriptionRow(_Base):
    """One row in the admin subscription management table."""
    id:               uuid.UUID
    user_id:          uuid.UUID
    user_name:        str
    user_email:       str
    plan_tier:        PlanTier
    plan_name:        str
    status:           SubscriptionStatus
    billing_interval: BillingInterval
    amount_paid:      int      # paise — total charged in current period
    billing_cycle_end: datetime
    created_at:       datetime


class AdminSubscriptionListResponse(_Base):
    total:     int
    page:      int
    page_size: int
    pages:     int
    items:     list[AdminSubscriptionRow]
    revenue_this_month: int    # paise — sum of completed payments this calendar month


# ═══════════════════════════════════════════════════════════════════════════════
# UPGRADE
# ═══════════════════════════════════════════════════════════════════════════════

class UpgradeSubscriptionRequest(_Base):
    """
    Payload for POST /subscription/upgrade.

    Upgrade flow for paid plans
    ---------------------------
    1. Call POST /payment/create-order with the target plan tier.
    2. User completes Razorpay checkout.
    3. Call POST /payment/verify to confirm payment.
    4. Call POST /subscription/upgrade with the gateway IDs returned by verify.

    Downgrading within the same tier cycle is not supported via this endpoint.
    """
    target_tier:      Annotated[
        PlanTier,
        Field(description="The tier to upgrade (or switch) to: basic | pro | enterprise."),
    ]
    billing_interval: BillingInterval = Field(
        default=BillingInterval.MONTHLY,
        description="Billing frequency for the new plan.",
    )

    # Optional — required for paid upgrades (pass after payment/verify completes)
    gateway_payment_id: Annotated[
        Optional[str],
        Field(default=None, description="Razorpay payment_id from the verify step."),
    ]
    gateway_order_id: Annotated[
        Optional[str],
        Field(default=None, description="Razorpay order_id from the create-order step."),
    ]
    gateway_signature: Annotated[
        Optional[str],
        Field(default=None, description="HMAC signature from Razorpay checkout."),
    ]


class UpgradeSubscriptionResponse(_Base):
    """Returned after a successful plan upgrade."""

    message:      str = "Subscription upgraded successfully."
    old_tier:     PlanTier
    new_tier:     PlanTier
    old_plan_name: str
    new_plan_name: str
    subscription: SubscriptionDetailResponse
    effective_at: datetime      # when the new plan takes effect (always immediately)
