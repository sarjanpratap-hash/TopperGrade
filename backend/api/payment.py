"""
backend/api/payment.py

FastAPI router for all Razorpay payment flows.
Prefix: /api/v1/payment   Tag: Payment

Endpoints
---------
POST /payment/create-order   — create Razorpay order before checkout
POST /payment/verify         — verify HMAC signature + activate subscription
POST /payment/webhook        — Razorpay event callbacks (no auth, signature-verified)
GET  /payment/history        — authenticated user's payment history (paginated)
GET  /payment/invoice/{id}   — single payment / invoice detail

Security model
--------------
• create-order / verify / history / invoice  — require JWT Bearer token
• webhook  — NO JWT (called by Razorpay servers); verified via HMAC-SHA256
  using RAZORPAY_WEBHOOK_SECRET.  Returns 200 unconditionally on signature
  failure to prevent Razorpay retry storms, but logs the anomaly.

Razorpay integration flow
--------------------------
  Frontend                  Backend                  Razorpay
  ─────────                 ───────                  ────────
  POST /payment/create-order ──────────────────────► create order
                             ◄── { order_id, key_id } ◄────────
  open checkout(order_id) ──────────────────────────────────────
                         User completes payment
  POST /payment/verify ─────────────────────────────────────────
  (gateway_order_id,         verify HMAC
   gateway_payment_id,       mark payment COMPLETED
   gateway_signature,        auto-activate subscription
   plan_tier)                ◄── { payment, subscription_id }
"""

import hashlib
import hmac
import json
import logging
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from database.config import AsyncSessionLocal
from models.user import User
from schemas.payment import (
    CreateOrderRequest,
    OrderResponse,
    PaymentResponse,
    VerifyPaymentRequest,
    VerifyPaymentResponse,
)
from schemas.subscription import (
    BillingInterval,
    CreateSubscriptionRequest,
)
from services.auth_service import get_current_user
from services.payment_service import (
    PaymentNotFoundError,
    PaymentService,
    PaymentVerificationError,
    _settings as _pay_settings,
)
from services.subscription_service import (
    ActiveSubscriptionExistsError,
    SubscriptionService,
)

logger = logging.getLogger(__name__)

# ─── Router ───────────────────────────────────────────────────────────────────

router = APIRouter(
    prefix="/payment",
    tags=["Payment"],
    responses={
        401: {
            "description": "Not authenticated.",
            "content": {"application/json": {"example": {"detail": "Not authenticated."}}},
        },
    },
)

# ─── Dependencies ─────────────────────────────────────────────────────────────

CurrentUser = Annotated[User, Depends(get_current_user)]


async def _get_db():
    async with AsyncSessionLocal() as session:
        yield session


DB = Annotated[AsyncSession, Depends(_get_db)]


# ═══════════════════════════════════════════════════════════════════════════════
# CREATE ORDER
# ═══════════════════════════════════════════════════════════════════════════════


@router.post(
    "/create-order",
    status_code=status.HTTP_201_CREATED,
    response_model=OrderResponse,
    summary="Create a Razorpay payment order",
    description="""
**Step 1 of the payment flow.**

Call this before opening the Razorpay checkout dialog on the frontend.

Returns the `order_id` and Razorpay `key_id` (publishable, safe to expose).
Pass these to the frontend Razorpay JS SDK to open the checkout.

**Plan pricing (INR):**

| Plan       | Monthly    | Annual      |
|------------|------------|-------------|
| Basic      | ₹499/month | ₹4,990/year |
| Pro        | ₹1,999/mo  | ₹19,990/yr  |
| Enterprise | Custom     | Custom      |

After the user completes payment, call `POST /payment/verify`.

**Stub mode:** when `RAZORPAY_KEY_ID` is not set, a stub `order_id` is returned
so the checkout flow can be tested without live credentials.
""",
    responses={
        500: {"description": "Failed to create Razorpay order."},
    },
)
async def create_payment_order(
    payload:      CreateOrderRequest,
    current_user: CurrentUser,
    db:           DB,
) -> OrderResponse:
    logger.info(
        "create_payment_order: user=%s plan=%s interval=%s",
        current_user.id, payload.plan_tier, payload.billing_interval,
    )
    try:
        return await PaymentService(db).create_order(current_user.id, payload)
    except Exception as exc:
        logger.exception("create_payment_order: unexpected error — %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to create payment order. Please try again.",
        ) from exc


# ═══════════════════════════════════════════════════════════════════════════════
# VERIFY PAYMENT
# ═══════════════════════════════════════════════════════════════════════════════


@router.post(
    "/verify",
    status_code=status.HTTP_200_OK,
    response_model=VerifyPaymentResponse,
    summary="Verify Razorpay payment and activate subscription",
    description="""
**Step 2 of the payment flow.**

Called by the frontend immediately after the Razorpay checkout completes.

What this endpoint does:
1. Verifies the HMAC-SHA256 signature from Razorpay.
2. Marks the `Payment` row as `COMPLETED`.
3. Generates an invoice number (`TG-YYYY-XXXXXX`).
4. Automatically activates the subscription for the purchased plan.

Returns the full payment record and the new `subscription_id`.

**HMAC verification** is skipped in stub/test mode (no `RAZORPAY_KEY_SECRET` set).
""",
    responses={
        400: {"description": "Invalid payment signature."},
        404: {"description": "Pending payment record not found."},
    },
)
async def verify_payment(
    payload:      VerifyPaymentRequest,
    current_user: CurrentUser,
    db:           DB,
) -> VerifyPaymentResponse:
    logger.info(
        "verify_payment: user=%s order=%s payment=%s",
        current_user.id, payload.gateway_order_id, payload.gateway_payment_id,
    )

    # ── 1. Verify HMAC + mark payment completed ───────────────────────────────
    try:
        response = await PaymentService(db).verify_and_activate(current_user.id, payload)
    except PaymentVerificationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    except PaymentNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc

    # ── 2. Auto-activate subscription ────────────────────────────────────────
    try:
        sub_payload = CreateSubscriptionRequest(
            plan_tier            = payload.plan_tier,
            billing_interval     = BillingInterval(payload.billing_interval),
            gateway_payment_id   = payload.gateway_payment_id,
            gateway_order_id     = payload.gateway_order_id,
            gateway_signature    = payload.gateway_signature,
        )
        sub_response = await SubscriptionService(db).create(current_user.id, sub_payload)
        response.subscription_id = sub_response.subscription.id
        logger.info(
            "verify_payment: subscription activated sub_id=%s plan=%s",
            sub_response.subscription.id, payload.plan_tier,
        )
    except ActiveSubscriptionExistsError:
        # User already has a subscription (e.g. duplicate call) — non-fatal
        logger.info(
            "verify_payment: user %s already has a subscription after payment verify — skipping activation.",
            current_user.id,
        )
    except Exception as exc:
        # Payment succeeded but subscription activation failed — critical; log and alert
        logger.critical(
            "verify_payment: payment verified but subscription activation FAILED "
            "user=%s payment=%s error=%s",
            current_user.id, payload.gateway_payment_id, exc,
        )
        # Do NOT 500 the response — payment already went through
        # Return with the original subscription_id (may be zero UUID)

    return response


# ═══════════════════════════════════════════════════════════════════════════════
# WEBHOOK
# ═══════════════════════════════════════════════════════════════════════════════


@router.post(
    "/webhook",
    status_code=status.HTTP_200_OK,
    include_in_schema=True,    # visible in Swagger for integration testing
    summary="Razorpay webhook endpoint",
    description="""
Receives lifecycle event callbacks from Razorpay servers.

**Authentication:** No JWT required.  
**Security:** Every request is verified using HMAC-SHA256 against
`RAZORPAY_WEBHOOK_SECRET`.  Invalid signatures return `400`.

**Handled events:**

| Event              | Action |
|--------------------|--------|
| `payment.captured` | Mark payment COMPLETED, update gateway IDs |
| `payment.failed`   | Mark payment FAILED, store failure reason |
| `refund.created`   | Log refund creation (no action — refunds are initiated via admin API) |

**All other events** are acknowledged (`200 ok`) without action.

**Razorpay best practices:**
- Respond within **5 seconds** (this handler is async and fast).
- Always return `200` on unknown events to prevent Razorpay retries.
""",
    responses={
        400: {"description": "Invalid webhook signature or malformed JSON."},
        200: {"description": "Event acknowledged."},
    },
)
async def razorpay_webhook(
    request: Request,
    db:      DB,
    x_razorpay_signature: Optional[str] = Header(default=None, alias="X-Razorpay-Signature"),
) -> dict:
    raw_body = await request.body()

    # ── Signature verification ────────────────────────────────────────────────
    if _pay_settings.razorpay_webhook_secret:
        if not x_razorpay_signature:
            logger.warning("webhook: missing X-Razorpay-Signature header")
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Missing X-Razorpay-Signature header.",
            )
        expected = hmac.new(
            _pay_settings.razorpay_webhook_secret.encode("utf-8"),
            raw_body,
            hashlib.sha256,
        ).hexdigest()
        if not hmac.compare_digest(expected, x_razorpay_signature):
            logger.warning("webhook: invalid HMAC signature — possible replay attack")
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid webhook signature.",
            )
    else:
        logger.debug("webhook: RAZORPAY_WEBHOOK_SECRET not set — skipping signature verification.")

    # ── Parse body ────────────────────────────────────────────────────────────
    try:
        data  = json.loads(raw_body)
        event = data.get("event", "")
    except (json.JSONDecodeError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Webhook body is not valid JSON.",
        ) from exc

    logger.info("webhook: received event=%r", event)

    # ── Dispatch to payment service ───────────────────────────────────────────
    try:
        await PaymentService(db).process_webhook(event, data)
    except Exception as exc:
        # Log but do NOT 5xx — Razorpay would retry
        logger.exception("webhook: error processing event=%r — %s", event, exc)

    return {"status": "ok", "event": event}


# ═══════════════════════════════════════════════════════════════════════════════
# PAYMENT HISTORY
# ═══════════════════════════════════════════════════════════════════════════════


@router.get(
    "/history",
    status_code=status.HTTP_200_OK,
    summary="Authenticated user's payment transaction history",
    description="""
Returns a paginated list of all payment transactions made by the
authenticated user (subscriptions, upgrades, refunds).

Most recent transactions appear first.

**Query parameters:** `page` (default 1) · `page_size` 1–50 (default 10)
""",
)
async def payment_history(
    current_user: CurrentUser,
    db:           DB,
    page:      int = Query(default=1,  ge=1,        description="Page number."),
    page_size: int = Query(default=10, ge=1, le=50,  description="Rows per page."),
) -> dict:
    """
    Returns the user's own payment history.
    TODO: add a dedicated PaymentService.list_by_user() method for full detail.
    For now delegates to the admin list filtered by user.
    """
    import sqlalchemy as sa                              # noqa: PLC0415
    from models.payment import Payment                   # noqa: PLC0415

    total_r = await db.execute(
        sa.select(sa.func.count()).select_from(Payment)
        .where(Payment.user_id == current_user.id)
    )
    total = int(total_r.scalar() or 0)

    rows = (await db.execute(
        sa.select(Payment)
        .where(Payment.user_id == current_user.id)
        .order_by(Payment.initiated_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )).scalars().all()

    payments = [
        {
            "id":                  str(p.id),
            "amount_display":      p.amount_display,
            "amount":              p.amount,
            "currency":            p.currency,
            "payment_type":        p.payment_type.value,
            "gateway":             p.gateway.value,
            "status":              p.status.value,
            "invoice_number":      p.invoice_number,
            "gateway_order_id":    p.gateway_order_id,
            "gateway_payment_id":  p.gateway_payment_id,
            "failure_reason":      p.failure_reason,
            "initiated_at":        p.initiated_at.isoformat(),
            "paid_at":             p.paid_at.isoformat() if p.paid_at else None,
        }
        for p in rows
    ]

    return {
        "total":     total,
        "page":      page,
        "page_size": page_size,
        "pages":     max(1, -(-total // page_size)),
        "payments":  payments,
    }


# ═══════════════════════════════════════════════════════════════════════════════
# PAYMENT DETAIL / INVOICE
# ═══════════════════════════════════════════════════════════════════════════════


@router.get(
    "/invoice/{payment_id}",
    status_code=status.HTTP_200_OK,
    response_model=PaymentResponse,
    summary="Get payment / invoice detail",
    description="""
Returns the full payment record for a specific transaction.

Only returns payments belonging to the authenticated user.
Admins can access any payment via `GET /admin/payments`.
""",
    responses={
        404: {"description": "Payment not found or does not belong to this user."},
    },
)
async def get_invoice(
    payment_id:   str,
    current_user: CurrentUser,
    db:           DB,
) -> PaymentResponse:
    import uuid as _uuid                                 # noqa: PLC0415
    import sqlalchemy as sa                              # noqa: PLC0415
    from models.payment import Payment                   # noqa: PLC0415
    from schemas.payment import PaymentGateway, PaymentStatus, PaymentType  # noqa: PLC0415

    try:
        pid = _uuid.UUID(payment_id)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="payment_id must be a valid UUID.",
        )

    result = await db.execute(
        sa.select(Payment)
        .where(Payment.id == pid)
        .where(Payment.user_id == current_user.id)
    )
    payment = result.scalar_one_or_none()
    if not payment:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Payment not found.",
        )

    return PaymentResponse(
        id                 = payment.id,
        user_id            = payment.user_id,
        subscription_id    = payment.subscription_id,
        amount             = payment.amount,
        currency           = payment.currency,
        tax_amount         = payment.tax_amount,
        amount_display     = payment.amount_display,
        payment_type       = PaymentType(payment.payment_type.value),
        gateway            = PaymentGateway(payment.gateway.value),
        status             = PaymentStatus(payment.status.value),
        invoice_number     = payment.invoice_number,
        gateway_order_id   = payment.gateway_order_id,
        gateway_payment_id = payment.gateway_payment_id,
        failure_reason     = payment.failure_reason,
        initiated_at       = payment.initiated_at,
        paid_at            = payment.paid_at,
    )
