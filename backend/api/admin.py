"""
backend/api/admin.py

FastAPI router for the TopperGrade Admin Panel.
All routes are prefixed /api/v1/admin and require ADMIN role.

Endpoints (original)
--------------------
GET  /admin/dashboard              — platform-wide KPI summary
GET  /admin/users                  — paginated user list with search + filter
GET  /admin/users/{user_id}        — single user detail
PATCH /admin/users/{user_id}/status — suspend / activate / delete user
GET  /admin/analytics              — revenue + usage analytics
GET  /admin/payments               — paginated payment list
POST /admin/payments/{id}/refund   — issue a refund

Endpoints (dashboard module)
-----------------------------
GET  /admin/stats                  — lightweight KPI stats (cached)
GET  /admin/recent-uploads         — paginated recent answer sheet uploads
GET  /admin/grade-distribution     — grade distribution with chart colors
GET  /admin/recent-activities      — merged activity feed (uploads + evals + registrations)
GET  /admin/export-all-results     — download all evaluated results as Excel
"""

import logging
import uuid
from datetime import datetime, timezone
from typing import Annotated, Optional

import sqlalchemy as sa
from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from database.config import AsyncSessionLocal
from models.answer_sheet import AnswerSheet
from models.payment import Payment, PaymentStatus, PaymentType
from models.subscription import SubscriptionStatus, UserSubscription
from models.user import User, UserRole
from schemas.admin import (
    AdminDashboardResponse,
    AdminStatsResponse,
    GradeDistributionResponse,
    PagedResponse,
    RecentActivityItem,
    RecentUploadItem,
)
from schemas.payment import RefundRequest, RevenueStats
from services.admin_service import AdminService
from services.auth_service import get_current_user
from services.payment_service import PaymentNotFoundError, PaymentService, RefundError

logger = logging.getLogger(__name__)

# ─── Router ───────────────────────────────────────────────────────────────────

router = APIRouter(
    prefix="/admin",
    tags=["Admin"],
    responses={
        401: {"description": "Not authenticated."},
        403: {"description": "Admin access required."},
    },
)

# ─── Auth ─────────────────────────────────────────────────────────────────────

CurrentUser = Annotated[User, Depends(get_current_user)]


def _require_admin(current_user: CurrentUser) -> User:
    if current_user.role != UserRole.ADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin access required.",
        )
    return current_user


AdminUser = Annotated[User, Depends(_require_admin)]


# ─── DB Dependency ────────────────────────────────────────────────────────────

async def _get_db():
    async with AsyncSessionLocal() as session:
        yield session

DB = Annotated[AsyncSession, Depends(_get_db)]


# ═══════════════════════════════════════════════════════════════════════════════
# DASHBOARD KPIs
# ═══════════════════════════════════════════════════════════════════════════════

@router.get(
    "/dashboard",
    status_code=status.HTTP_200_OK,
    summary="Admin dashboard KPIs",
    description="""
Returns platform-wide key performance indicators for the admin home dashboard.

Includes:
- User counts by role
- Exam and answer-sheet totals
- Monthly revenue and active subscriptions
- OCR and AI grading usage (current month)
""",
)
async def admin_dashboard(current_user: AdminUser, db: DB) -> dict:
    now = datetime.now(timezone.utc)
    mo_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)

    # ── User counts ───────────────────────────────────────────────────────────
    total_users    = (await db.execute(sa.select(sa.func.count()).select_from(User))).scalar() or 0
    total_teachers = (await db.execute(sa.select(sa.func.count()).select_from(User).where(User.role == UserRole.TEACHER))).scalar() or 0
    total_students = (await db.execute(sa.select(sa.func.count()).select_from(User).where(User.role == UserRole.STUDENT))).scalar() or 0

    # ── Exam / sheet counts ───────────────────────────────────────────────────
    total_sheets   = (await db.execute(sa.select(sa.func.count()).select_from(AnswerSheet))).scalar() or 0

    # ── Revenue (completed subscription payments this month) ──────────────────
    monthly_rev = (await db.execute(
        sa.select(sa.func.coalesce(sa.func.sum(Payment.amount), 0))
        .where(Payment.status == PaymentStatus.COMPLETED)
        .where(Payment.payment_type == PaymentType.SUBSCRIPTION)
        .where(Payment.paid_at >= mo_start)
    )).scalar() or 0

    # ── Active subscriptions ──────────────────────────────────────────────────
    active_subs = (await db.execute(
        sa.select(sa.func.count()).select_from(UserSubscription)
        .where(UserSubscription.status == SubscriptionStatus.ACTIVE)
    )).scalar() or 0

    # ── OCR + AI grading usage (month) from usage counters ───────────────────
    ocr_usage = (await db.execute(
        sa.select(sa.func.coalesce(sa.func.sum(UserSubscription.ocr_calls_used), 0))
        .where(UserSubscription.billing_cycle_start >= mo_start)
    )).scalar() or 0
    ai_usage = (await db.execute(
        sa.select(sa.func.coalesce(sa.func.sum(UserSubscription.ai_grading_calls_used), 0))
        .where(UserSubscription.billing_cycle_start >= mo_start)
    )).scalar() or 0

    return {
        "total_users":           int(total_users),
        "total_teachers":        int(total_teachers),
        "total_students":        int(total_students),
        "total_answer_sheets":   int(total_sheets),
        "monthly_revenue_paise": int(monthly_rev),
        "monthly_revenue_display": f"₹{int(monthly_rev) / 100:,.2f}",
        "active_subscriptions":  int(active_subs),
        "ocr_usage_this_month":  int(ocr_usage),
        "ai_grading_this_month": int(ai_usage),
        "computed_at":           now.isoformat(),
    }


# ═══════════════════════════════════════════════════════════════════════════════
# USER MANAGEMENT
# ═══════════════════════════════════════════════════════════════════════════════

@router.get(
    "/users",
    status_code=status.HTTP_200_OK,
    summary="Paginated user list with search and filter",
    description="""
Returns all registered users.

**Search:** `q` matches against name or email (case-insensitive).  
**Filter:** `role` limits to teacher / student / admin.  
**Filter:** `is_active` limits to active or suspended accounts.
""",
)
async def list_users(
    current_user: AdminUser,
    db:           DB,
    q:            Optional[str] = Query(default=None, description="Search name or email."),
    role:         Optional[str] = Query(default=None, description="Filter by role: teacher|student|admin."),
    is_active:    Optional[bool]= Query(default=None, description="Filter by active status."),
    page:         int           = Query(default=1,   ge=1),
    page_size:    int           = Query(default=20,  ge=1, le=100),
) -> dict:
    stmt = sa.select(User).order_by(User.created_at.desc())

    if q:
        like = f"%{q.lower()}%"
        stmt = stmt.where(
            sa.or_(
                sa.func.lower(User.name).like(like),
                sa.func.lower(User.email).like(like),
            )
        )
    if role:
        stmt = stmt.where(User.role == role)
    if is_active is not None:
        stmt = stmt.where(User.is_active == is_active)

    total  = (await db.execute(sa.select(sa.func.count()).select_from(stmt.subquery()))).scalar() or 0
    result = await db.execute(stmt.offset((page - 1) * page_size).limit(page_size))
    users  = result.scalars().all()

    return {
        "total":     int(total),
        "page":      page,
        "page_size": page_size,
        "pages":     max(1, -(-int(total) // page_size)),
        "users": [
            {
                "id":         str(u.id),
                "name":       u.name,
                "email":      u.email,
                "role":       u.role.value,
                "is_active":  u.is_active,
                "is_verified":u.is_verified,
                "created_at": u.created_at.isoformat(),
            }
            for u in users
        ],
    }


@router.get(
    "/users/{user_id}",
    status_code=status.HTTP_200_OK,
    summary="Get single user detail",
)
async def get_user(user_id: uuid.UUID, current_user: AdminUser, db: DB) -> dict:
    result = await db.execute(sa.select(User).where(User.id == user_id))
    user   = result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")
    return {
        "id":         str(user.id),
        "name":       user.name,
        "email":      user.email,
        "role":       user.role.value,
        "is_active":  user.is_active,
        "is_verified":user.is_verified,
        "created_at": user.created_at.isoformat(),
        "updated_at": user.updated_at.isoformat(),
    }


@router.patch(
    "/users/{user_id}/status",
    status_code=status.HTTP_200_OK,
    summary="Suspend, activate, or delete a user",
    description="""
`action`:
- `suspend`  — set is_active = false (user cannot log in)
- `activate` — set is_active = true
- `delete`   — permanently delete (irreversible)
""",
)
async def update_user_status(
    user_id:      uuid.UUID,
    current_user: AdminUser,
    db:           DB,
    action:       str = Query(..., description="suspend | activate | delete"),
) -> dict:
    if action not in ("suspend", "activate", "delete"):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="action must be 'suspend', 'activate', or 'delete'.",
        )
    result = await db.execute(sa.select(User).where(User.id == user_id))
    user   = result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")
    if user.id == current_user.id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Admins cannot modify their own account status.")

    if action == "delete":
        await db.delete(user)
        await db.commit()
        logger.warning("Admin %s deleted user %s", current_user.id, user_id)
        return {"message": f"User {user_id} permanently deleted."}

    user.is_active = action == "activate"
    await db.commit()
    state = "activated" if user.is_active else "suspended"
    logger.info("Admin %s %s user %s", current_user.id, state, user_id)
    return {"message": f"User {user_id} {state}.", "is_active": user.is_active}


# ═══════════════════════════════════════════════════════════════════════════════
# ANALYTICS
# ═══════════════════════════════════════════════════════════════════════════════

@router.get(
    "/analytics",
    status_code=status.HTTP_200_OK,
    response_model=RevenueStats,
    summary="Revenue and usage analytics for admin",
)
async def admin_analytics(current_user: AdminUser, db: DB) -> RevenueStats:
    return await PaymentService(db).get_revenue_stats()


# ═══════════════════════════════════════════════════════════════════════════════
# PAYMENTS
# ═══════════════════════════════════════════════════════════════════════════════

@router.get(
    "/payments",
    status_code=status.HTTP_200_OK,
    summary="Paginated payment transaction list",
)
async def list_payments(
    current_user:  AdminUser,
    db:            DB,
    page:          int           = Query(default=1,  ge=1),
    page_size:     int           = Query(default=20, ge=1, le=100),
    status_filter: Optional[str] = Query(default=None, alias="status"),
):
    return await PaymentService(db).list_payments(page=page, page_size=page_size, status_filter=status_filter)


@router.post(
    "/payments/{payment_id}/refund",
    status_code=status.HTTP_200_OK,
    summary="Issue a refund for a completed payment",
)
async def refund_payment(
    payment_id:   uuid.UUID,
    payload:      RefundRequest,
    current_user: AdminUser,
    db:           DB,
):
    try:
        return await PaymentService(db).refund(payment_id, payload)
    except PaymentNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except RefundError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


# ═══════════════════════════════════════════════════════════════════════════════
# DASHBOARD MODULE — NEW ENDPOINTS
# ═══════════════════════════════════════════════════════════════════════════════


@router.get(
    "/stats",
    status_code=status.HTTP_200_OK,
    response_model=AdminStatsResponse,
    summary="Lightweight admin KPI stats",
    description="""
Returns the core platform KPIs without chart data.
Faster than `/admin/dashboard` since it skips distribution / trend arrays.

**Cached in Redis for 5 minutes.** The `cached` field in the response
indicates whether the data came from cache or was freshly computed.

KPIs included:
- Total students, teachers, users
- New users registered today
- Total / evaluated / pending / failed answer sheets
- Average marks %, pass rate
- Monthly and cumulative revenue (INR)
- Active subscription count
- OCR + AI grading call counts for the current month
""",
    tags=["Admin"],
)
async def admin_stats(
    current_user: AdminUser,
    db:           DB,
) -> AdminStatsResponse:
    try:
        return await AdminService().get_stats(db)
    except Exception as exc:
        logger.exception("admin_stats: unexpected error — %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to fetch admin stats.",
        ) from exc


@router.get(
    "/dashboard",
    status_code=status.HTTP_200_OK,
    response_model=AdminDashboardResponse,
    summary="Full admin dashboard (KPIs + charts + activity feed)",
    description="""
Returns every dataset needed to render the admin dashboard in a single call:

| Section               | Description |
|-----------------------|-------------|
| `stats`               | All platform KPIs (user counts, revenue, AI usage) |
| `grade_distribution`  | Count per grade (A+, A, B+, … F) with chart colors |
| `marks_distribution`  | Histogram buckets (0–10 %, 10–20 %, …) |
| `subject_performance` | Per-subject average, pass rate, top grade |
| `daily_uploads`       | Upload + evaluation counts for the last 30 days |
| `revenue_trend`       | Monthly revenue + subscriber count for last 12 months |
| `recent_activities`   | Mixed feed: uploads, evaluations, registrations |

**Cached in Redis for 5 minutes.**
""",
    tags=["Admin"],
)
async def admin_dashboard_full(
    current_user: AdminUser,
    db:           DB,
) -> AdminDashboardResponse:
    try:
        return await AdminService().get_dashboard(db)
    except Exception as exc:
        logger.exception("admin_dashboard_full: unexpected error — %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to load admin dashboard.",
        ) from exc


@router.get(
    "/recent-uploads",
    status_code=status.HTTP_200_OK,
    response_model=PagedResponse[RecentUploadItem],
    summary="Paginated recent answer sheet uploads",
    description="""
Returns all uploaded answer sheets ordered by upload time (newest first).

**Query parameters:**
- `page` — 1-indexed page number (default: 1)
- `page_size` — items per page, 1–100 (default: 20)

Each item includes:
- File name, type, size
- Upload / OCR / grading pipeline statuses
- Name of the uploading teacher (if available)
- Upload timestamp

**Cached per page in Redis for 1 minute.**
""",
    tags=["Admin"],
)
async def admin_recent_uploads(
    current_user: AdminUser,
    db:           DB,
    page:      int = Query(default=1,  ge=1,       description="Page number (1-indexed)."),
    page_size: int = Query(default=20, ge=1, le=100, description="Items per page."),
) -> PagedResponse[RecentUploadItem]:
    try:
        return await AdminService().get_recent_uploads(db, page=page, page_size=page_size)
    except Exception as exc:
        logger.exception("admin_recent_uploads: unexpected error — %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to fetch recent uploads.",
        ) from exc


@router.get(
    "/grade-distribution",
    status_code=status.HTTP_200_OK,
    response_model=GradeDistributionResponse,
    summary="Platform-wide grade distribution for charts",
    description="""
Returns the count and percentage of students in each letter grade bucket
(A+, A, B+, B, C, D, F) across all evaluated answer sheets.

Each bucket includes a `color` hex value ready for use in a chart library.

**Cached in Redis for 10 minutes.**
""",
    tags=["Admin"],
)
async def admin_grade_distribution(
    current_user: AdminUser,
    db:           DB,
) -> GradeDistributionResponse:
    try:
        return await AdminService().get_grade_distribution(db)
    except Exception as exc:
        logger.exception("admin_grade_distribution: unexpected error — %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to fetch grade distribution.",
        ) from exc


@router.get(
    "/recent-activities",
    status_code=status.HTTP_200_OK,
    response_model=list[RecentActivityItem],
    summary="Recent platform activity feed (uploads + evaluations + registrations)",
    description="""
Returns the most recent platform events merged into a single chronological
activity feed.

Event types:
- `registration` — new user signed up
- `upload`       — answer sheet uploaded
- `evaluation`   — AI grading completed

**Query parameters:**
- `limit` — maximum events to return, 1–50 (default: 10)

Results are **not cached** (always live) because they drive a real-time feed widget.
""",
    tags=["Admin"],
)
async def admin_recent_activities(
    current_user: AdminUser,
    db:           DB,
    limit: int = Query(default=10, ge=1, le=50, description="Maximum number of activity items."),
) -> list[RecentActivityItem]:
    try:
        svc = AdminService()
        return await svc._fetch_recent_activities(db, limit=limit)  # noqa: SLF001
    except Exception as exc:
        logger.exception("admin_recent_activities: unexpected error — %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to fetch recent activities.",
        ) from exc


@router.get(
    "/export-all-results",
    status_code=status.HTTP_200_OK,
    summary="Download all evaluated results as a single Excel workbook",
    description="""
Generates and streams an Excel (.xlsx) file containing every evaluated
answer sheet on the platform.

Columns:
- Student Name
- Roll Number (derived from sheet ID)
- Subject
- Total Marks / Max Marks / Percentage
- Grade
- Evaluation Date

**Capped at 5,000 rows** for performance.  For larger exports contact
the platform administrator.

The download is **always fresh** (not cached).
""",
    tags=["Admin"],
    response_class=StreamingResponse,
    responses={
        200: {
            "content": {
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": {}
            },
            "description": "Excel workbook download.",
        }
    },
)
async def admin_export_all_results(
    current_user: AdminUser,
    db:           DB,
) -> StreamingResponse:
    try:
        svc             = AdminService()
        xlsx_bytes, filename = await svc.export_all_results(db)
    except Exception as exc:
        logger.exception("admin_export_all_results: unexpected error — %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to generate export.",
        ) from exc

    import io  # noqa: PLC0415
    return StreamingResponse(
        content    = io.BytesIO(xlsx_bytes),
        media_type = (
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        ),
        headers    = {
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Content-Length":      str(len(xlsx_bytes)),
        },
    )
