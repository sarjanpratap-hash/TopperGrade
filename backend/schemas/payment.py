"""
backend/schemas/payment.py

Pydantic v2 schemas for the Payment module.

Groups
------
  1. Enums      – PaymentStatus, PaymentGateway, PaymentType
  2. Request    – CreateOrderRequest, VerifyPaymentRequest, RefundRequest
  3. Response   – PaymentResponse, OrderResponse, RefundResponse
  4. Admin      – AdminPaymentRow, AdminPaymentListResponse, RevenueStats
  5. Webhook    – RazorpayWebhookPayload (gateway callback parsing)
"""

import uuid
from datetime import datetime
from enum import Enum
from typing import Annotated, Any, Optional

from pydantic import BaseModel, ConfigDict, Field


# ─── Base ─────────────────────────────────────────────────────────────────────

class _Base(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        populate_by_name=True,
        str_strip_whitespace=True,
    )


# ═══════════════════════════════════════════════════════════════════════════════
# ENUMS
# ═══════════════════════════════════════════════════════════════════════════════

class PaymentStatus(str, Enum):
    PENDING            = "pending"
    COMPLETED          = "completed"
    FAILED             = "failed"
    REFUNDED           = "refunded"
    PARTIALLY_REFUNDED = "partially_refunded"


class PaymentGateway(str, Enum):
    RAZORPAY = "razorpay"
    STRIPE   = "stripe"
    MANUAL   = "manual"


class PaymentType(str, Enum):
    SUBSCRIPTION = "subscription"
    UPGRADE      = "upgrade"
    REFUND       = "refund"


# ═══════════════════════════════════════════════════════════════════════════════
# REQUEST SCHEMAS
# ═══════════════════════════════════════════════════════════════════════════════

class CreateOrderRequest(_Base):
    """
    POST /payment/create-order

    Frontend calls this before opening the Razorpay checkout dialog.
    Returns the gateway order ID that the frontend passes to checkout.
    """
    plan_tier:        str   # "basic" | "pro" | "enterprise"
    billing_interval: str = "monthly"
    currency:         str = Field(default="INR", max_length=3)


class VerifyPaymentRequest(_Base):
    """
    POST /payment/verify

    Called by the frontend after the user completes the Razorpay checkout.
    Backend verifies the HMAC signature before activating the subscription.
    """
    gateway_order_id:   Annotated[str, Field(min_length=1, description="order_id from Razorpay.")]
    gateway_payment_id: Annotated[str, Field(min_length=1, description="payment_id from Razorpay.")]
    gateway_signature:  Annotated[str, Field(min_length=1, description="HMAC signature from Razorpay.")]
    plan_tier:          str
    billing_interval:   str = "monthly"


class RefundRequest(_Base):
    """POST /admin/payments/{payment_id}/refund"""
    amount:   Annotated[
        Optional[int],
        Field(default=None, ge=1, description="Amount to refund in paise.  None = full refund."),
    ]
    reason:   Annotated[
        Optional[str],
        Field(default=None, max_length=500, description="Reason for refund (internal note)."),
    ]


# ═══════════════════════════════════════════════════════════════════════════════
# RESPONSE SCHEMAS
# ═══════════════════════════════════════════════════════════════════════════════

class OrderResponse(_Base):
    """Returned by POST /payment/create-order."""
    order_id:       str          # Razorpay order ID
    amount:         int          # paise
    currency:       str
    key_id:         str          # Razorpay publishable key (safe to expose)
    payment_log_id: uuid.UUID    # our internal pending Payment row ID


class PaymentResponse(_Base):
    """Single payment record — used in list rows and detail views."""
    id:                 uuid.UUID
    user_id:            uuid.UUID
    subscription_id:    Optional[uuid.UUID]
    amount:             int
    currency:           str
    tax_amount:         int
    amount_display:     str       # "₹499.00"
    payment_type:       PaymentType
    gateway:            PaymentGateway
    status:             PaymentStatus
    invoice_number:     Optional[str]
    gateway_order_id:   Optional[str]
    gateway_payment_id: Optional[str]
    failure_reason:     Optional[str]
    initiated_at:       datetime
    paid_at:            Optional[datetime]


class VerifyPaymentResponse(_Base):
    message:      str = "Payment verified and subscription activated."
    payment:      PaymentResponse
    subscription_id: uuid.UUID


class RefundResponse(_Base):
    message:        str
    refund_payment: PaymentResponse


# ═══════════════════════════════════════════════════════════════════════════════
# ADMIN
# ═══════════════════════════════════════════════════════════════════════════════

class AdminPaymentRow(_Base):
    """One row in the admin payments table."""
    id:              uuid.UUID
    user_name:       str
    user_email:      str
    invoice_number:  Optional[str]
    amount_display:  str
    amount:          int
    currency:        str
    payment_type:    PaymentType
    gateway:         PaymentGateway
    status:          PaymentStatus
    paid_at:         Optional[datetime]
    initiated_at:    datetime


class AdminPaymentListResponse(_Base):
    total:     int
    page:      int
    page_size: int
    pages:     int
    items:     list[AdminPaymentRow]


class RevenueStats(_Base):
    """
    Revenue summary for the admin analytics dashboard.
    All monetary values are in paise.
    """
    total_revenue_all_time:  int
    revenue_this_month:      int
    revenue_last_month:      int
    revenue_growth_pct:      float    # month-over-month % change
    total_transactions:      int
    successful_transactions: int
    failed_transactions:     int
    average_transaction:     int
    currency:                str = "INR"


# ═══════════════════════════════════════════════════════════════════════════════
# WEBHOOK (Razorpay)
# ═══════════════════════════════════════════════════════════════════════════════

class RazorpayWebhookPayload(_Base):
    """
    Subset of Razorpay webhook body used for payment capture events.
    Full body is stored in Payment.gateway_response for audit.
    """
    model_config = ConfigDict(extra="allow")  # Razorpay sends many extra fields

    event:    str
    payload:  Optional[dict[str, Any]] = None
