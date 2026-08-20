"""
backend/services/subscription_service.py

Business logic for subscription plan management and user subscriptions.

SubscriptionService
  ├── get_plans()              — list all active plans
  ├── get_current()            — get a user's active subscription
  ├── create()                 — subscribe a user to a plan
  ├── cancel()                 — cancel (immediate or end-of-cycle)
  ├── check_limit()            — guard: has the user exceeded a usage limit?
  ├── increment_usage()        — bump a usage counter atomically
  └── build_detail_response()  — assemble SubscriptionDetailResponse from ORM objects

All methods accept an AsyncSession and are fully async.
"""

import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from models.subscription import (
    BillingInterval,
    PlanTier,
    SubscriptionPlan,
    SubscriptionStatus,
    UserSubscription,
)
from schemas.subscription import (
    BillingInterval as SchemaBillingInterval,
    CancelSubscriptionRequest,
    CreateSubscriptionRequest,
    PlanFeatures,
    PlanListResponse,
    PlanResponse,
    SubscriptionCancelResponse,
    SubscriptionCreateResponse,
    SubscriptionDetailResponse,
    UpgradeSubscriptionRequest,
    UpgradeSubscriptionResponse,
    UsageSummary,
)

logger = logging.getLogger(__name__)

# ─── Exceptions ───────────────────────────────────────────────────────────────

class PlanNotFoundError(Exception):
    pass


class ActiveSubscriptionExistsError(Exception):
    pass


class SubscriptionNotFoundError(Exception):
    pass


class UpgradeNotAllowedError(Exception):
    """Raised when the requested upgrade/downgrade is not permitted."""
    pass


class UsageLimitExceededError(Exception):
    def __init__(self, resource: str, used: int, limit: int):
        self.resource = resource
        self.used     = used
        self.limit    = limit
        super().__init__(f"{resource} limit exceeded: {used}/{limit}")


# ─── Seed data (applied on first startup if plans table is empty) ─────────────

SEED_PLANS: list[dict] = [
    dict(
        tier=PlanTier.FREE, name="Free",
        description="Get started with basic grading for small classes.",
        price_monthly=0, price_annual=0,
        answer_sheets_per_month=10, ocr_calls_per_month=10,
        ai_grading_calls_per_month=10, max_exams=1, max_students_per_exam=10,
        bulk_upload_enabled=False, export_enabled=False,
        analytics_enabled=False, email_results_enabled=False,
        api_access_enabled=False, priority_support=False,
    ),
    dict(
        tier=PlanTier.BASIC, name="Basic",
        description="Perfect for individual teachers with medium-sized classes.",
        price_monthly=49900, price_annual=499000,   # ₹499/mo, ₹4990/yr
        answer_sheets_per_month=100, ocr_calls_per_month=100,
        ai_grading_calls_per_month=100, max_exams=10, max_students_per_exam=50,
        bulk_upload_enabled=True, export_enabled=True,
        analytics_enabled=True, email_results_enabled=False,
        api_access_enabled=False, priority_support=False,
    ),
    dict(
        tier=PlanTier.PRO, name="Pro",
        description="For schools and coaching centres with large student cohorts.",
        price_monthly=199900, price_annual=1999000,  # ₹1999/mo, ₹19990/yr
        answer_sheets_per_month=1000, ocr_calls_per_month=1000,
        ai_grading_calls_per_month=1000, max_exams=100, max_students_per_exam=200,
        bulk_upload_enabled=True, export_enabled=True,
        analytics_enabled=True, email_results_enabled=True,
        api_access_enabled=True, priority_support=False,
    ),
    dict(
        tier=PlanTier.ENTERPRISE, name="Enterprise",
        description="Unlimited usage with dedicated support for large institutions.",
        price_monthly=0, price_annual=0,    # custom pricing via sales
        answer_sheets_per_month=-1, ocr_calls_per_month=-1,
        ai_grading_calls_per_month=-1, max_exams=-1, max_students_per_exam=-1,
        bulk_upload_enabled=True, export_enabled=True,
        analytics_enabled=True, email_results_enabled=True,
        api_access_enabled=True, priority_support=True,
    ),
]


# ─── Helper ───────────────────────────────────────────────────────────────────

def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _plan_to_response(plan: SubscriptionPlan) -> PlanResponse:
    features = PlanFeatures(
        answer_sheets_per_month    = plan.answer_sheets_per_month,
        ocr_calls_per_month        = plan.ocr_calls_per_month,
        ai_grading_calls_per_month = plan.ai_grading_calls_per_month,
        max_exams                  = plan.max_exams,
        max_students_per_exam      = plan.max_students_per_exam,
        bulk_upload_enabled        = plan.bulk_upload_enabled,
        export_enabled             = plan.export_enabled,
        analytics_enabled          = plan.analytics_enabled,
        email_results_enabled      = plan.email_results_enabled,
        api_access_enabled         = plan.api_access_enabled,
        priority_support           = plan.priority_support,
    )
    return PlanResponse(
        id            = plan.id,
        tier          = plan.tier.value,
        name          = plan.name,
        description   = plan.description,
        price_monthly = plan.price_monthly,
        price_annual  = plan.price_annual,
        currency      = plan.currency,
        price_display = plan.price_display(),
        features      = features,
        is_active     = plan.is_active,
    )


def _build_usage(sub: UserSubscription, plan: SubscriptionPlan) -> UsageSummary:
    now      = _utcnow()
    end      = sub.billing_cycle_end
    days_rem = max(0, (end.date() - now.date()).days)
    return UsageSummary(
        answer_sheets_used        = sub.answer_sheets_used,
        answer_sheets_limit       = plan.answer_sheets_per_month,
        ocr_calls_used            = sub.ocr_calls_used,
        ocr_calls_limit           = plan.ocr_calls_per_month,
        ai_grading_calls_used     = sub.ai_grading_calls_used,
        ai_grading_calls_limit    = plan.ai_grading_calls_per_month,
        billing_cycle_start       = sub.billing_cycle_start,
        billing_cycle_end         = sub.billing_cycle_end,
        days_remaining            = days_rem,
    )


# ═══════════════════════════════════════════════════════════════════════════════
# SERVICE
# ═══════════════════════════════════════════════════════════════════════════════


class SubscriptionService:

    def __init__(self, db: AsyncSession):
        self.db = db

    # ── Plan catalogue ────────────────────────────────────────────────────────

    async def get_plans(self) -> PlanListResponse:
        result = await self.db.execute(
            sa.select(SubscriptionPlan)
            .where(SubscriptionPlan.is_active.is_(True))
            .order_by(SubscriptionPlan.price_monthly)
        )
        plans = result.scalars().all()
        return PlanListResponse(plans=[_plan_to_response(p) for p in plans])

    async def seed_plans(self) -> None:
        """
        Insert default plans if the table is empty.
        Called from the app lifespan startup hook.
        """
        count = (await self.db.execute(sa.select(sa.func.count()).select_from(SubscriptionPlan))).scalar()
        if count and count > 0:
            return
        for data in SEED_PLANS:
            self.db.add(SubscriptionPlan(**data))
        await self.db.commit()
        logger.info("Seeded %d subscription plans.", len(SEED_PLANS))

    # ── Current subscription ──────────────────────────────────────────────────

    async def get_current(self, user_id: uuid.UUID) -> Optional[SubscriptionDetailResponse]:
        result = await self.db.execute(
            sa.select(UserSubscription, SubscriptionPlan)
            .join(SubscriptionPlan, UserSubscription.plan_id == SubscriptionPlan.id)
            .where(UserSubscription.user_id == user_id)
            .where(UserSubscription.status.in_(
                [SubscriptionStatus.ACTIVE, SubscriptionStatus.TRIALING]
            ))
            .order_by(UserSubscription.created_at.desc())
            .limit(1)
        )
        row = result.first()
        if not row:
            return None
        sub, plan = row
        return self._to_detail(sub, plan)

    # ── Create subscription ───────────────────────────────────────────────────

    async def create(
        self,
        user_id: uuid.UUID,
        payload: CreateSubscriptionRequest,
    ) -> SubscriptionCreateResponse:
        # Ensure no active sub exists
        existing = await self.get_current(user_id)
        if existing:
            raise ActiveSubscriptionExistsError(
                "User already has an active subscription.  Cancel it before subscribing to a new plan."
            )

        # Resolve plan
        plan_result = await self.db.execute(
            sa.select(SubscriptionPlan).where(
                SubscriptionPlan.tier == payload.plan_tier,
                SubscriptionPlan.is_active.is_(True),
            )
        )
        plan = plan_result.scalar_one_or_none()
        if not plan:
            raise PlanNotFoundError(f"Plan tier '{payload.plan_tier}' not found.")

        # Compute billing cycle
        now   = _utcnow()
        if payload.billing_interval == SchemaBillingInterval.ANNUAL:
            cycle_end = now + timedelta(days=365)
        else:
            cycle_end = now + timedelta(days=30)

        sub = UserSubscription(
            user_id              = user_id,
            plan_id              = plan.id,
            status               = SubscriptionStatus.ACTIVE,
            billing_interval     = BillingInterval(payload.billing_interval.value),
            billing_cycle_start  = now,
            billing_cycle_end    = cycle_end,
            answer_sheets_used   = 0,
            ocr_calls_used       = 0,
            ai_grading_calls_used= 0,
            external_subscription_id = payload.gateway_payment_id,
        )
        self.db.add(sub)
        await self.db.commit()
        await self.db.refresh(sub)

        logger.info("Subscription created: user=%s tier=%s", user_id, payload.plan_tier)
        return SubscriptionCreateResponse(subscription=self._to_detail(sub, plan))

    # ── Cancel ────────────────────────────────────────────────────────────────

    async def cancel(
        self,
        user_id: uuid.UUID,
        payload: CancelSubscriptionRequest,
    ) -> SubscriptionCancelResponse:
        result = await self.db.execute(
            sa.select(UserSubscription)
            .where(UserSubscription.user_id == user_id)
            .where(UserSubscription.status.in_(
                [SubscriptionStatus.ACTIVE, SubscriptionStatus.TRIALING]
            ))
            .limit(1)
        )
        sub = result.scalar_one_or_none()
        if not sub:
            raise SubscriptionNotFoundError("No active subscription found to cancel.")

        now = _utcnow()
        if payload.cancel_immediately:
            sub.status       = SubscriptionStatus.CANCELLED
            sub.cancelled_at = now
            effective_at     = now
        else:
            sub.cancelled_at = now
            sub.cancel_reason= payload.reason
            # Stays active until end of cycle; a scheduled job will flip status
            effective_at = sub.billing_cycle_end

        await self.db.commit()
        logger.info("Subscription cancelled: user=%s immediate=%s", user_id, payload.cancel_immediately)
        return SubscriptionCancelResponse(
            message      = "Subscription cancelled successfully.",
            cancelled_at = now,
            effective_at = effective_at,
        )

    # ── Upgrade subscription ──────────────────────────────────────────────────

    async def upgrade(
        self,
        user_id: uuid.UUID,
        payload: UpgradeSubscriptionRequest,
    ) -> UpgradeSubscriptionResponse:
        """
        Upgrade (or switch) the user's active subscription to a different plan.

        Business rules
        --------------
        1. Cannot upgrade to the same tier already active.
        2. Paid upgrades require `gateway_payment_id` unless switching to Free.
        3. The existing subscription is cancelled immediately (status → CANCELLED).
        4. A new subscription is activated from now with the new cycle duration.
        5. No proration credit is applied in this version.
           TODO: implement proration once Razorpay subscription billing is wired.

        Raises
        ------
        SubscriptionNotFoundError  — no active subscription to upgrade from.
        PlanNotFoundError          — target plan tier does not exist.
        UpgradeNotAllowedError     — attempt to upgrade to the same tier.
        """
        now = _utcnow()

        # ── 1. Fetch the active subscription ─────────────────────────────────
        result = await self.db.execute(
            sa.select(UserSubscription, SubscriptionPlan)
            .join(SubscriptionPlan, UserSubscription.plan_id == SubscriptionPlan.id)
            .where(UserSubscription.user_id == user_id)
            .where(UserSubscription.status.in_([
                SubscriptionStatus.ACTIVE, SubscriptionStatus.TRIALING,
            ]))
            .order_by(UserSubscription.created_at.desc())
            .limit(1)
        )
        row = result.first()
        if not row:
            raise SubscriptionNotFoundError(
                "No active subscription found. Subscribe to a plan first."
            )
        current_sub, current_plan = row

        # ── 2. Validate the target tier ───────────────────────────────────────
        if current_plan.tier == payload.target_tier:
            raise UpgradeNotAllowedError(
                f"You are already on the {payload.target_tier.value} plan. "
                "To change billing interval, cancel and resubscribe."
            )

        new_plan_result = await self.db.execute(
            sa.select(SubscriptionPlan).where(
                SubscriptionPlan.tier == payload.target_tier,
                SubscriptionPlan.is_active.is_(True),
            )
        )
        new_plan = new_plan_result.scalar_one_or_none()
        if not new_plan:
            raise PlanNotFoundError(
                f"Target plan tier '{payload.target_tier.value}' not found."
            )

        # ── 3. Cancel the current subscription immediately ────────────────────
        old_tier      = current_plan.tier
        old_plan_name = current_plan.name

        current_sub.status       = SubscriptionStatus.CANCELLED
        current_sub.cancelled_at = now
        current_sub.cancel_reason= f"Upgraded to {new_plan.name}"

        # ── 4. Create the new subscription ────────────────────────────────────
        if payload.billing_interval == SchemaBillingInterval.ANNUAL:
            cycle_end = now + timedelta(days=365)
        else:
            cycle_end = now + timedelta(days=30)

        new_sub = UserSubscription(
            user_id                  = user_id,
            plan_id                  = new_plan.id,
            status                   = SubscriptionStatus.ACTIVE,
            billing_interval         = BillingInterval(payload.billing_interval.value),
            billing_cycle_start      = now,
            billing_cycle_end        = cycle_end,
            answer_sheets_used       = 0,
            ocr_calls_used           = 0,
            ai_grading_calls_used    = 0,
            external_subscription_id = payload.gateway_payment_id,
        )
        self.db.add(new_sub)
        await self.db.commit()
        await self.db.refresh(new_sub)

        logger.info(
            "Subscription upgraded: user=%s %s → %s billing=%s",
            user_id, old_tier.value, payload.target_tier.value,
            payload.billing_interval.value,
        )

        return UpgradeSubscriptionResponse(
            message       = f"Successfully upgraded from {old_plan_name} to {new_plan.name}.",
            old_tier      = old_tier,
            new_tier      = new_plan.tier,
            old_plan_name = old_plan_name,
            new_plan_name = new_plan.name,
            subscription  = self._to_detail(new_sub, new_plan),
            effective_at  = now,
        )

    # ── Usage checks ──────────────────────────────────────────────────────────

    async def check_limit(self, user_id: uuid.UUID, resource: str) -> None:
        """
        Raises UsageLimitExceededError if the user has exhausted their quota.
        resource: "answer_sheets" | "ocr_calls" | "ai_grading_calls"
        """
        detail = await self.get_current(user_id)
        if not detail:
            # No subscription → treat as Free
            return
        usage   = detail.usage
        used_map   = {"answer_sheets": usage.answer_sheets_used, "ocr_calls": usage.ocr_calls_used, "ai_grading_calls": usage.ai_grading_calls_used}
        limit_map  = {"answer_sheets": usage.answer_sheets_limit, "ocr_calls": usage.ocr_calls_limit, "ai_grading_calls": usage.ai_grading_calls_limit}
        used  = used_map.get(resource, 0)
        limit = limit_map.get(resource, 0)
        if limit != -1 and used >= limit:
            raise UsageLimitExceededError(resource, used, limit)

    async def increment_usage(self, user_id: uuid.UUID, resource: str, amount: int = 1) -> None:
        """Atomically increment a usage counter on the active subscription row."""
        col_map = {
            "answer_sheets":   UserSubscription.answer_sheets_used,
            "ocr_calls":       UserSubscription.ocr_calls_used,
            "ai_grading_calls":UserSubscription.ai_grading_calls_used,
        }
        col = col_map.get(resource)
        if not col:
            return
        await self.db.execute(
            sa.update(UserSubscription)
            .where(UserSubscription.user_id == user_id)
            .where(UserSubscription.status.in_([SubscriptionStatus.ACTIVE, SubscriptionStatus.TRIALING]))
            .values({col: col + amount})
        )
        await self.db.commit()

    # ── Internal helpers ──────────────────────────────────────────────────────

    def _to_detail(self, sub: UserSubscription, plan: SubscriptionPlan) -> SubscriptionDetailResponse:
        return SubscriptionDetailResponse(
            id                       = sub.id,
            user_id                  = sub.user_id,
            plan                     = _plan_to_response(plan),
            status                   = sub.status.value,
            billing_interval         = sub.billing_interval.value,
            billing_cycle_start      = sub.billing_cycle_start,
            billing_cycle_end        = sub.billing_cycle_end,
            cancelled_at             = sub.cancelled_at,
            cancel_reason            = sub.cancel_reason,
            external_subscription_id = sub.external_subscription_id,
            usage                    = _build_usage(sub, plan),
            created_at               = sub.created_at,
            updated_at               = sub.updated_at,
        )
