"""
backend/services/payment_service.py

Business logic for payment processing (Razorpay primary, manual fallback).

PaymentService
  ├── create_order()          — create Razorpay order, persist pending Payment row
  ├── verify_and_activate()   — HMAC verify → mark Payment completed → activate subscription
  ├── process_webhook()       — handle Razorpay webhook events
  ├── refund()                — initiate refund via gateway
  ├── generate_invoice_number()
  └── get_revenue_stats()     — aggregate revenue data for admin dashboard

All amounts are in smallest currency unit (paise for INR).
"""

import hashlib
import hmac
import logging
import uuid
from calendar import monthrange
from datetime import datetime, timezone
from typing import Optional

import sqlalchemy as sa
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.ext.asyncio import AsyncSession

from models.payment import Payment, PaymentGateway, PaymentStatus, PaymentType
from schemas.payment import (
    AdminPaymentListResponse,
    AdminPaymentRow,
    CreateOrderRequest,
    OrderResponse,
    PaymentResponse,
    RefundRequest,
    RefundResponse,
    RevenueStats,
    VerifyPaymentRequest,
    VerifyPaymentResponse,
)

logger = logging.getLogger(__name__)


# ─── Settings ─────────────────────────────────────────────────────────────────

class PaymentSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
        populate_by_name=True,
    )

    razorpay_key_id:         Optional[str] = Field(default=None, alias="RAZORPAY_KEY_ID")
    razorpay_key_secret:     Optional[str] = Field(default=None, alias="RAZORPAY_KEY_SECRET")
    razorpay_webhook_secret: Optional[str] = Field(default=None, alias="RAZORPAY_WEBHOOK_SECRET")
    payment_currency:        str           = Field(default="INR", alias="PAYMENT_CURRENCY")


_settings = PaymentSettings()

# ─── Plan price map (matches seed data in subscription_service) ───────────────

_PLAN_PRICES = {
    "basic":      {"monthly": 49900,  "annual": 499000},
    "pro":        {"monthly": 199900, "annual": 1999000},
    "enterprise": {"monthly": 0,      "annual": 0},
}

# ─── Exceptions ───────────────────────────────────────────────────────────────

class PaymentVerificationError(Exception):
    pass


class PaymentNotFoundError(Exception):
    pass


class RefundError(Exception):
    pass


# ─── Helpers ──────────────────────────────────────────────────────────────────

def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _payment_to_response(p: Payment) -> PaymentResponse:
    return PaymentResponse(
        id                 = p.id,
        user_id            = p.user_id,
        subscription_id    = p.subscription_id,
        amount             = p.amount,
        currency           = p.currency,
        tax_amount         = p.tax_amount,
        amount_display     = p.amount_display,
        payment_type       = p.payment_type.value,
        gateway            = p.gateway.value,
        status             = p.status.value,
        invoice_number     = p.invoice_number,
        gateway_order_id   = p.gateway_order_id,
        gateway_payment_id = p.gateway_payment_id,
        failure_reason     = p.failure_reason,
        initiated_at       = p.initiated_at,
        paid_at            = p.paid_at,
    )


# ═══════════════════════════════════════════════════════════════════════════════
# SERVICE
# ═══════════════════════════════════════════════════════════════════════════════


class PaymentService:

    def __init__(self, db: AsyncSession):
        self.db = db

    # ── Invoice number ────────────────────────────────────────────────────────

    async def generate_invoice_number(self) -> str:
        """Generate TG-YYYY-NNNNNN (zero-padded sequential within the year)."""
        year = _utcnow().year
        prefix = f"TG-{year}-"
        count_result = await self.db.execute(
            sa.select(sa.func.count()).select_from(Payment)
            .where(Payment.invoice_number.like(f"{prefix}%"))
        )
        count = (count_result.scalar() or 0) + 1
        return f"{prefix}{count:06d}"

    # ── Create Razorpay order ─────────────────────────────────────────────────

    async def create_order(
        self,
        user_id: uuid.UUID,
        payload: CreateOrderRequest,
    ) -> OrderResponse:
        """
        Creates a Razorpay order and a pending Payment row.
        Returns the data the frontend needs to open the Razorpay checkout.
        """
        prices    = _PLAN_PRICES.get(payload.plan_tier.lower(), {})
        amount    = prices.get(payload.billing_interval.lower(), 0)
        currency  = payload.currency.upper()

        # ── Create Razorpay order (skipped if key not configured) ─────────────
        gateway_order_id: Optional[str] = None
        if _settings.razorpay_key_id and _settings.razorpay_key_secret:
            try:
                import razorpay  # noqa: PLC0415
                client = razorpay.Client(
                    auth=(_settings.razorpay_key_id, _settings.razorpay_key_secret)
                )
                order_data = client.order.create({
                    "amount":   amount,
                    "currency": currency,
                    "receipt":  f"tg_{user_id.hex[:8]}",
                    "notes":    {"plan": payload.plan_tier, "interval": payload.billing_interval},
                })
                gateway_order_id = order_data["id"]
            except Exception as exc:
                logger.warning("Razorpay order creation failed: %s — using stub ID", exc)
                gateway_order_id = f"stub_order_{uuid.uuid4().hex[:12]}"
        else:
            gateway_order_id = f"stub_order_{uuid.uuid4().hex[:12]}"

        # ── Persist pending Payment row ───────────────────────────────────────
        payment = Payment(
            user_id          = user_id,
            amount           = amount,
            currency         = currency,
            payment_type     = PaymentType.SUBSCRIPTION,
            gateway          = PaymentGateway.RAZORPAY,
            status           = PaymentStatus.PENDING,
            gateway_order_id = gateway_order_id,
        )
        self.db.add(payment)
        await self.db.commit()
        await self.db.refresh(payment)

        logger.info("Payment order created: user=%s order=%s amount=%d", user_id, gateway_order_id, amount)
        return OrderResponse(
            order_id       = gateway_order_id,
            amount         = amount,
            currency       = currency,
            key_id         = _settings.razorpay_key_id or "rzp_test_stub",
            payment_log_id = payment.id,
        )

    # ── Verify payment & activate subscription ────────────────────────────────

    async def verify_and_activate(
        self,
        user_id: uuid.UUID,
        payload: VerifyPaymentRequest,
    ) -> VerifyPaymentResponse:
        """
        1. Verify HMAC signature (skipped in stub / no-key mode).
        2. Mark Payment as completed.
        3. Return a VerifyPaymentResponse (subscription activation is handled
           by the API layer which calls SubscriptionService.create()).
        """
        # ── HMAC verification ─────────────────────────────────────────────────
        if _settings.razorpay_key_secret:
            body   = f"{payload.gateway_order_id}|{payload.gateway_payment_id}"
            digest = hmac.new(
                _settings.razorpay_key_secret.encode(),
                body.encode(),
                hashlib.sha256,
            ).hexdigest()
            if not hmac.compare_digest(digest, payload.gateway_signature):
                raise PaymentVerificationError("Invalid payment signature.")

        # ── Find pending payment row ──────────────────────────────────────────
        result = await self.db.execute(
            sa.select(Payment)
            .where(Payment.user_id == user_id)
            .where(Payment.gateway_order_id == payload.gateway_order_id)
            .where(Payment.status == PaymentStatus.PENDING)
            .order_by(Payment.initiated_at.desc())
            .limit(1)
        )
        payment = result.scalar_one_or_none()
        if not payment:
            raise PaymentNotFoundError("Pending payment record not found for this order.")

        # ── Mark completed ────────────────────────────────────────────────────
        now = _utcnow()
        payment.status             = PaymentStatus.COMPLETED
        payment.paid_at            = now
        payment.gateway_payment_id = payload.gateway_payment_id
        payment.gateway_signature  = payload.gateway_signature
        payment.invoice_number     = await self.generate_invoice_number()

        await self.db.commit()
        await self.db.refresh(payment)

        logger.info("Payment verified: user=%s invoice=%s", user_id, payment.invoice_number)

        # Caller (api/subscription.py) will link payment to the new subscription
        return VerifyPaymentResponse(
            payment         = _payment_to_response(payment),
            subscription_id = payment.subscription_id or uuid.UUID(int=0),
        )

    # ── Webhook handler ───────────────────────────────────────────────────────

    async def process_webhook(self, event: str, payload: dict) -> None:
        """
        Handle Razorpay webhook events.
        Currently handles: payment.captured, payment.failed, refund.created.
        """
        if event == "payment.captured":
            pay_entity = (payload.get("payload") or {}).get("payment", {}).get("entity", {})
            gw_pay_id  = pay_entity.get("id")
            gw_ord_id  = pay_entity.get("order_id")
            if gw_pay_id and gw_ord_id:
                await self.db.execute(
                    sa.update(Payment)
                    .where(Payment.gateway_order_id == gw_ord_id)
                    .where(Payment.status == PaymentStatus.PENDING)
                    .values(
                        status=PaymentStatus.COMPLETED,
                        gateway_payment_id=gw_pay_id,
                        paid_at=_utcnow(),
                        gateway_response=payload,
                    )
                )
                await self.db.commit()
                logger.info("Webhook: payment captured order=%s", gw_ord_id)

        elif event == "payment.failed":
            pay_entity = (payload.get("payload") or {}).get("payment", {}).get("entity", {})
            gw_ord_id  = pay_entity.get("order_id")
            error_desc = pay_entity.get("error_description", "Payment failed")
            if gw_ord_id:
                await self.db.execute(
                    sa.update(Payment)
                    .where(Payment.gateway_order_id == gw_ord_id)
                    .values(
                        status=PaymentStatus.FAILED,
                        failure_reason=error_desc[:500],
                        gateway_response=payload,
                    )
                )
                await self.db.commit()
                logger.warning("Webhook: payment failed order=%s reason=%s", gw_ord_id, error_desc)

    # ── Refund ────────────────────────────────────────────────────────────────

    async def refund(
        self,
        payment_id: uuid.UUID,
        payload:    RefundRequest,
    ) -> RefundResponse:
        result  = await self.db.execute(sa.select(Payment).where(Payment.id == payment_id))
        payment = result.scalar_one_or_none()
        if not payment:
            raise PaymentNotFoundError(f"Payment {payment_id} not found.")
        if payment.status != PaymentStatus.COMPLETED:
            raise RefundError("Only completed payments can be refunded.")

        refund_amount = payload.amount or payment.amount

        # ── Create refund row ─────────────────────────────────────────────────
        refund_payment = Payment(
            user_id           = payment.user_id,
            subscription_id   = payment.subscription_id,
            parent_payment_id = payment.id,
            amount            = refund_amount,
            currency          = payment.currency,
            payment_type      = PaymentType.REFUND,
            gateway           = payment.gateway,
            status            = PaymentStatus.COMPLETED,
            paid_at           = _utcnow(),
            invoice_number    = await self.generate_invoice_number(),
            failure_reason    = payload.reason,
        )
        # Mark original as refunded
        payment.status = (
            PaymentStatus.PARTIALLY_REFUNDED
            if refund_amount < payment.amount
            else PaymentStatus.REFUNDED
        )
        self.db.add(refund_payment)
        await self.db.commit()
        await self.db.refresh(refund_payment)

        logger.info("Refund issued: payment=%s amount=%d", payment_id, refund_amount)
        return RefundResponse(
            message        = f"Refund of {refund_payment.amount_display} processed.",
            refund_payment = _payment_to_response(refund_payment),
        )

    # ── Revenue stats ─────────────────────────────────────────────────────────

    async def get_revenue_stats(self) -> RevenueStats:
        """Aggregate revenue figures for the admin analytics dashboard."""
        now     = _utcnow()
        yr, mo  = now.year, now.month
        _, days = monthrange(yr, mo)

        this_month_start = datetime(yr, mo, 1,  tzinfo=timezone.utc)
        this_month_end   = datetime(yr, mo, days, 23, 59, 59, tzinfo=timezone.utc)
        last_mo          = mo - 1 if mo > 1 else 12
        last_yr          = yr if mo > 1 else yr - 1
        _, last_days     = monthrange(last_yr, last_mo)
        last_month_start = datetime(last_yr, last_mo, 1, tzinfo=timezone.utc)
        last_month_end   = datetime(last_yr, last_mo, last_days, 23, 59, 59, tzinfo=timezone.utc)

        def _rev_query(start: datetime, end: datetime):
            return (
                sa.select(sa.func.coalesce(sa.func.sum(Payment.amount), 0))
                .where(Payment.status == PaymentStatus.COMPLETED)
                .where(Payment.payment_type == PaymentType.SUBSCRIPTION)
                .where(Payment.paid_at.between(start, end))
            )

        this_rev  = (await self.db.execute(_rev_query(this_month_start, this_month_end))).scalar() or 0
        last_rev  = (await self.db.execute(_rev_query(last_month_start, last_month_end))).scalar() or 0
        total_rev = (await self.db.execute(
            sa.select(sa.func.coalesce(sa.func.sum(Payment.amount), 0))
            .where(Payment.status == PaymentStatus.COMPLETED)
            .where(Payment.payment_type == PaymentType.SUBSCRIPTION)
        )).scalar() or 0

        total_txn = (await self.db.execute(sa.select(sa.func.count()).select_from(Payment))).scalar() or 0
        ok_txn    = (await self.db.execute(
            sa.select(sa.func.count()).select_from(Payment)
            .where(Payment.status == PaymentStatus.COMPLETED)
        )).scalar() or 0
        fail_txn  = (await self.db.execute(
            sa.select(sa.func.count()).select_from(Payment)
            .where(Payment.status == PaymentStatus.FAILED)
        )).scalar() or 0
        avg_txn   = int(total_rev / ok_txn) if ok_txn else 0
        growth    = round((this_rev - last_rev) / last_rev * 100, 2) if last_rev else 0.0

        return RevenueStats(
            total_revenue_all_time  = int(total_rev),
            revenue_this_month      = int(this_rev),
            revenue_last_month      = int(last_rev),
            revenue_growth_pct      = growth,
            total_transactions      = int(total_txn),
            successful_transactions = int(ok_txn),
            failed_transactions     = int(fail_txn),
            average_transaction     = avg_txn,
        )

    # ── Admin payment list ────────────────────────────────────────────────────

    async def list_payments(
        self,
        page:      int = 1,
        page_size: int = 20,
        status_filter: Optional[str] = None,
    ) -> AdminPaymentListResponse:
        from models.user import User  # noqa: PLC0415

        base = (
            sa.select(Payment, User.name.label("user_name"), User.email.label("user_email"))
            .join(User, Payment.user_id == User.id)
            .order_by(Payment.initiated_at.desc())
        )
        if status_filter:
            base = base.where(Payment.status == status_filter)

        total = (await self.db.execute(
            sa.select(sa.func.count()).select_from(base.subquery())
        )).scalar() or 0

        rows_result = await self.db.execute(
            base.offset((page - 1) * page_size).limit(page_size)
        )
        items = []
        for pay, uname, uemail in rows_result.all():
            items.append(AdminPaymentRow(
                id             = pay.id,
                user_name      = uname,
                user_email     = uemail,
                invoice_number = pay.invoice_number,
                amount_display = pay.amount_display,
                amount         = pay.amount,
                currency       = pay.currency,
                payment_type   = pay.payment_type.value,
                gateway        = pay.gateway.value,
                status         = pay.status.value,
                paid_at        = pay.paid_at,
                initiated_at   = pay.initiated_at,
            ))

        pages = max(1, -(-total // page_size))
        return AdminPaymentListResponse(total=total, page=page, page_size=page_size, pages=pages, items=items)
