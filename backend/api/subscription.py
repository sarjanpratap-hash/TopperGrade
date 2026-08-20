"""
backend/api/subscription.py

FastAPI router for subscription plan management.
Tag: Subscription   (no prefix — routes carry their own /subscription/* paths)

Endpoints
---------
GET  /subscription/plans               — public plan catalogue
GET  /subscription/current             — authenticated user's active subscription
POST /subscription/create              — subscribe to a plan (Free: no payment)
POST /subscription/upgrade             — upgrade/switch active plan
POST /subscription/cancel              — cancel active subscription

Payment endpoints live in api/payment.py:
    POST /payment/create-order
    POST /payment/verify
    POST /payment/webhook
    GET  /payment/history
    GET  /payment/invoice/{id}
"""

import logging
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from database.config import AsyncSessionLocal
from models.user import User
from schemas.subscription import (
    CancelSubscriptionRequest,
    CreateSubscriptionRequest,
    PlanListResponse,
    SubscriptionCancelResponse,
    SubscriptionCreateResponse,
    SubscriptionDetailResponse,
    UpgradeSubscriptionRequest,
    UpgradeSubscriptionResponse,
)
from services.auth_service import get_current_user
from services.subscription_service import (
    ActiveSubscriptionExistsError,
    PlanNotFoundError,
    SubscriptionNotFoundError,
    SubscriptionService,
    UpgradeNotAllowedError,
)

logger = logging.getLogger(__name__)

# ─── Router ───────────────────────────────────────────────────────────────────

router = APIRouter(tags=["Subscription"])

# ─── Dependencies ─────────────────────────────────────────────────────────────

CurrentUser = Annotated[User, Depends(get_current_user)]


async def _get_db():
    async with AsyncSessionLocal() as session:
        yield session


DB = Annotated[AsyncSession, Depends(_get_db)]


# ═══════════════════════════════════════════════════════════════════════════════
# PLAN CATALOGUE  (public — no auth required)
# ═══════════════════════════════════════════════════════════════════════════════


@router.get(
    "/subscription/plans",
    status_code=status.HTTP_200_OK,
    response_model=PlanListResponse,
    summary="List all available subscription plans",
    description="""
Returns all active subscription plans in ascending price order.

| Tier       | Price            | Sheets/month | Key Features |
|------------|------------------|-------------|--------------|
| Free       | ₹0               | 10          | Basic OCR only |
| Basic      | ₹499/month       | 500         | OCR + AI Grading + Excel Export |
| Pro        | ₹1,999/month     | Unlimited   | All features + Bulk Upload + Priority OCR |
| Enterprise | Custom (contact) | Unlimited   | All features + API Access + Dedicated Support |

Plans are seeded from `services/subscription_service.SEED_PLANS` on first startup.
""",
)
async def list_plans(db: DB) -> PlanListResponse:
    return await SubscriptionService(db).get_plans()


# ═══════════════════════════════════════════════════════════════════════════════
# CURRENT SUBSCRIPTION
# ═══════════════════════════════════════════════════════════════════════════════


@router.get(
    "/subscription/current",
    status_code=status.HTTP_200_OK,
    response_model=Optional[SubscriptionDetailResponse],
    summary="Get the authenticated user's active subscription",
    description="""
Returns the full subscription detail including:
- Plan features and limits
- Current billing cycle dates
- Usage counters for the current period (answer sheets, OCR calls, AI grading calls)
- Days remaining in the current cycle

Returns **`null`** when the user has no active subscription.
The frontend should treat `null` as the Free tier with default limits.
""",
)
async def get_current_subscription(
    current_user: CurrentUser,
    db:           DB,
) -> Optional[SubscriptionDetailResponse]:
    return await SubscriptionService(db).get_current(current_user.id)


# ═══════════════════════════════════════════════════════════════════════════════
# CREATE SUBSCRIPTION
# ═══════════════════════════════════════════════════════════════════════════════


@router.post(
    "/subscription/create",
    status_code=status.HTTP_201_CREATED,
    response_model=SubscriptionCreateResponse,
    summary="Subscribe to a plan",
    description="""
Subscribes the authenticated user to a plan.

**Free plan** — pass `plan_tier: "free"`, no payment data required.

**Paid plans** — complete the Razorpay checkout flow first:
1. `POST /payment/create-order` → get `order_id` + `key_id`
2. User completes Razorpay checkout
3. `POST /payment/verify` → payment confirmed + subscription auto-activated

After `POST /payment/verify` succeeds the subscription is already active —
you **do not** need to call this endpoint again for paid plans.

Returns `409 Conflict` if the user already has an active subscription.
""",
    responses={
        201: {"description": "Subscription created successfully."},
        409: {"description": "User already has an active subscription."},
        404: {"description": "Plan not found."},
    },
)
async def create_subscription(
    payload:      CreateSubscriptionRequest,
    current_user: CurrentUser,
    db:           DB,
) -> SubscriptionCreateResponse:
    try:
        return await SubscriptionService(db).create(current_user.id, payload)
    except ActiveSubscriptionExistsError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except PlanNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except Exception as exc:
        logger.exception("create_subscription: unexpected error — %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to create subscription.",
        ) from exc


# ═══════════════════════════════════════════════════════════════════════════════
# UPGRADE SUBSCRIPTION
# ═══════════════════════════════════════════════════════════════════════════════


@router.post(
    "/subscription/upgrade",
    status_code=status.HTTP_200_OK,
    response_model=UpgradeSubscriptionResponse,
    summary="Upgrade or switch active subscription plan",
    description="""
Upgrades (or changes) the authenticated user's current subscription to a
different plan tier.

**Upgrade flow for paid plans:**
1. `POST /payment/create-order` with `plan_tier` set to the target tier.
2. User completes Razorpay checkout.
3. `POST /payment/verify` to confirm payment → returns `gateway_payment_id`.
4. `POST /subscription/upgrade` with the verified `gateway_payment_id`.

**Free tier switch:**  
Pass `target_tier: "free"` with no payment fields — immediate downgrade.

**Business rules:**
- Cannot upgrade to the **same** tier (returns `400`).
- Current subscription is cancelled **immediately** — no proration in v1.
- New subscription starts at the time of this request.
- Usage counters reset to 0 for the new cycle.

TODO: add proration credit once Razorpay subscription billing is integrated.
""",
    responses={
        200: {"description": "Subscription upgraded successfully."},
        400: {"description": "Already on the requested tier."},
        404: {"description": "No active subscription or plan not found."},
    },
)
async def upgrade_subscription(
    payload:      UpgradeSubscriptionRequest,
    current_user: CurrentUser,
    db:           DB,
) -> UpgradeSubscriptionResponse:
    logger.info(
        "upgrade_subscription: user=%s target=%s interval=%s",
        current_user.id, payload.target_tier, payload.billing_interval,
    )
    try:
        return await SubscriptionService(db).upgrade(current_user.id, payload)
    except UpgradeNotAllowedError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    except SubscriptionNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except PlanNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except Exception as exc:
        logger.exception("upgrade_subscription: unexpected error — %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to upgrade subscription.",
        ) from exc


# ═══════════════════════════════════════════════════════════════════════════════
# CANCEL SUBSCRIPTION
# ═══════════════════════════════════════════════════════════════════════════════


@router.post(
    "/subscription/cancel",
    status_code=status.HTTP_200_OK,
    response_model=SubscriptionCancelResponse,
    summary="Cancel active subscription",
    description="""
Cancels the authenticated user's active subscription.

| `cancel_immediately` | Behaviour |
|----------------------|-----------|
| `false` *(default)*  | Subscription stays active until `billing_cycle_end`; no further charges |
| `true`               | Access is revoked immediately |

The `effective_at` field in the response shows exactly when access ends.

A cancelled subscription can be renewed by subscribing to a plan again
(`POST /subscription/create`).
""",
    responses={
        200: {"description": "Subscription cancelled successfully."},
        404: {"description": "No active subscription found."},
    },
)
async def cancel_subscription(
    payload:      CancelSubscriptionRequest,
    current_user: CurrentUser,
    db:           DB,
) -> SubscriptionCancelResponse:
    logger.info(
        "cancel_subscription: user=%s immediate=%s",
        current_user.id, payload.cancel_immediately,
    )
    try:
        return await SubscriptionService(db).cancel(current_user.id, payload)
    except SubscriptionNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
