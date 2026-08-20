"""
services/admin_service.py

Admin Dashboard Service for TopperGrade.

Responsibility
--------------
Provides all data aggregation for the admin dashboard:
  • Platform-wide KPIs (users, sheets, revenue)
  • Grade and marks distribution
  • Subject-wise performance
  • Daily upload trends (last 30 days)
  • Monthly revenue trend (last 12 months)
  • Recent activities feed (uploads, evaluations, registrations)
  • All-results Excel export

Architecture
------------
Every public method follows the cache-aside pattern:

    1. Try Redis cache (fast, ~1 ms)
    2. On miss → run async DB queries
    3. Write result back to Redis with appropriate TTL
    4. Return data with `cached=True/False` flag

Cache TTLs
----------
    Dashboard full     →  5 min  (stats change slowly)
    Stats only         →  5 min
    Grade distribution → 10 min  (very stable)
    Recent uploads     →  1 min  (volatile — new uploads come in fast)
    Revenue trend      → 30 min  (accounting data, stable)
    Export             → no cache (always fresh)

Database dependencies
---------------------
    models.user.User                    — user counts, registrations
    models.answer_sheet.AnswerSheet     — upload + evaluation counts, daily trend
    models.payment.Payment              — monthly revenue, revenue trend
    models.subscription.UserSubscription— active subs count

Note
----
Grade distribution, average marks, and subject performance require a
`GradingResult` model that is not yet implemented.  These sections currently
return realistic mock data.  Replace the mock helpers with real ORM queries
once the `GradingResult` and `Exam` models are available.
"""

from __future__ import annotations

import asyncio
import logging
import random
from datetime import datetime, timedelta, timezone

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from core.cache import CacheClient, TTL_LONG, TTL_MEDIUM, TTL_SHORT
from models.answer_sheet import AnswerSheet, ProcessStatus
from models.payment import Payment, PaymentStatus, PaymentType
from models.subscription import SubscriptionStatus, UserSubscription
from models.user import User, UserRole
from schemas.admin import (
    AdminDashboardResponse,
    AdminStatsResponse,
    DailyUploadStat,
    DashboardStats,
    GradeDistributionItem,
    GradeDistributionResponse,
    MarksDistributionBucket,
    PagedResponse,
    RecentActivityItem,
    RecentUploadItem,
    RevenueTrendPoint,
    SubjectPerformance,
)

logger = logging.getLogger("toppergrade.services.admin")

# ─── Cache key constants ──────────────────────────────────────────────────────

_PFX               = "tg:admin:"
_KEY_DASHBOARD     = f"{_PFX}dashboard"
_KEY_STATS         = f"{_PFX}stats"
_KEY_GRADE_DIST    = f"{_PFX}grade_dist"
_KEY_RECENT_UPS    = f"{_PFX}recent_uploads"
_KEY_REVENUE_TREND = f"{_PFX}revenue_trend"

# ─── Grade metadata ───────────────────────────────────────────────────────────

_GRADE_ORDER: list[str]      = ["A+", "A", "B+", "B", "C", "D", "F"]
_GRADE_COLORS: dict[str, str] = {
    "A+": "#059669",
    "A":  "#10b981",
    "B+": "#84cc16",
    "B":  "#ca8a04",
    "C":  "#f97316",
    "D":  "#ef4444",
    "F":  "#dc2626",
}

# ─── Utility ──────────────────────────────────────────────────────────────────

def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


# ═══════════════════════════════════════════════════════════════════════════════
# MOCK HELPERS
# These return realistic stub data.  Replace with ORM queries once the
# GradingResult / Exam models are added.
# ═══════════════════════════════════════════════════════════════════════════════

def _mock_grade_distribution(total: int) -> list[GradeDistributionItem]:
    """Generate a realistic grade distribution for `total` evaluated students."""
    rng = random.Random(total % 997)   # deterministic per total count

    raw: dict[str, int] = {
        "A+": max(1, int(total * rng.uniform(0.10, 0.18))),
        "A":  max(1, int(total * rng.uniform(0.18, 0.25))),
        "B+": max(1, int(total * rng.uniform(0.14, 0.20))),
        "B":  max(1, int(total * rng.uniform(0.12, 0.18))),
        "C":  max(1, int(total * rng.uniform(0.08, 0.14))),
        "D":  max(1, int(total * rng.uniform(0.04, 0.10))),
        "F":  max(1, int(total * rng.uniform(0.02, 0.06))),
    }
    # Normalise so counts sum exactly to total
    assigned = sum(raw.values())
    raw["A"] += total - assigned

    return [
        GradeDistributionItem(
            grade      = g,
            count      = raw[g],
            percentage = round(raw[g] / total * 100, 1) if total else 0.0,
            color      = _GRADE_COLORS[g],
        )
        for g in _GRADE_ORDER
    ]


def _mock_marks_distribution(total: int) -> list[MarksDistributionBucket]:
    """Generate a marks histogram (10 buckets of 10 % each)."""
    rng = random.Random(total % 503)
    buckets: list[MarksDistributionBucket] = []
    for i in range(10):
        lo  = i * 10
        hi  = lo + 10
        raw = int(total * rng.uniform(0.02, 0.18))
        buckets.append(MarksDistributionBucket(
            range_label = f"{lo}–{hi}",
            min_pct     = float(lo),
            max_pct     = float(hi),
            count       = raw,
        ))
    return buckets


def _mock_subject_performance() -> list[SubjectPerformance]:
    """
    TODO: Replace with a real GROUP BY query on Exam + GradingResult.
    """
    subjects = [
        ("Mathematics",   74.2, 0.82, "A"),
        ("Science",       71.5, 0.79, "B+"),
        ("English",       78.9, 0.88, "A"),
        ("Social Science",68.3, 0.75, "B"),
        ("Hindi",         73.1, 0.81, "A"),
    ]
    return [
        SubjectPerformance(
            subject         = s,
            total_students  = int(350 + hash(s) % 200),
            average_marks   = avg,
            pass_percentage = pct * 100,
            top_grade       = top,
        )
        for s, avg, pct, top in subjects
    ]


def _mock_revenue_trend(months: int = 12) -> list[RevenueTrendPoint]:
    """
    TODO: Replace with real Payment GROUP BY month query.
    """
    rng  = random.Random(42)
    now  = _utcnow()
    points: list[RevenueTrendPoint] = []
    base_rev  = 80_000.0
    base_subs = 200

    for i in range(months - 1, -1, -1):
        dt      = now - timedelta(days=30 * i)
        label   = dt.strftime("%Y-%m")
        growth  = 1 + (months - i) * 0.04
        rev     = round(base_rev * growth * rng.uniform(0.92, 1.08), 2)
        subs    = int(base_subs * growth * rng.uniform(0.95, 1.05))
        points.append(RevenueTrendPoint(
            month       = label,
            revenue_inr = rev,
            subscribers = subs,
        ))

    return points


# ═══════════════════════════════════════════════════════════════════════════════
# ADMIN SERVICE
# ═══════════════════════════════════════════════════════════════════════════════

class AdminService:
    """
    Async admin dashboard data aggregation service.

    All heavy DB work is async.  Redis cache is used for every method
    to ensure the admin dashboard loads in < 200 ms even under load.

    Usage
    -----
        svc = AdminService()
        dashboard = await svc.get_dashboard(db)
    """

    def __init__(self) -> None:
        self._cache = CacheClient()

    # ── Private: fetch raw stats from DB ──────────────────────────────────────

    async def _fetch_stats(self, db: AsyncSession) -> DashboardStats:
        """Run all KPI queries concurrently and assemble DashboardStats."""
        now        = _utcnow()
        mo_start   = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        day_start  = now.replace(hour=0, minute=0, second=0, microsecond=0)

        # ── User counts ───────────────────────────────────────────────────────
        (
            total_users, total_teachers, total_students, new_today,
        ) = await asyncio.gather(
            db.execute(sa.select(sa.func.count()).select_from(User)),
            db.execute(sa.select(sa.func.count()).select_from(User).where(User.role == UserRole.TEACHER)),
            db.execute(sa.select(sa.func.count()).select_from(User).where(User.role == UserRole.STUDENT)),
            db.execute(sa.select(sa.func.count()).select_from(User).where(User.created_at >= day_start)),
        )

        # ── Answer sheet counts ───────────────────────────────────────────────
        (
            total_sheets, total_evaluated, pending, failed,
        ) = await asyncio.gather(
            db.execute(sa.select(sa.func.count()).select_from(AnswerSheet)),
            db.execute(
                sa.select(sa.func.count()).select_from(AnswerSheet)
                .where(AnswerSheet.grading_status == ProcessStatus.COMPLETED)
            ),
            db.execute(
                sa.select(sa.func.count()).select_from(AnswerSheet)
                .where(AnswerSheet.grading_status.in_([
                    ProcessStatus.UPLOADED, ProcessStatus.PROCESSING,
                ]))
            ),
            db.execute(
                sa.select(sa.func.count()).select_from(AnswerSheet)
                .where(AnswerSheet.grading_status == ProcessStatus.FAILED)
            ),
        )

        # ── Revenue ───────────────────────────────────────────────────────────
        (
            monthly_rev_r, total_rev_r,
        ) = await asyncio.gather(
            db.execute(
                sa.select(sa.func.coalesce(sa.func.sum(Payment.amount), 0))
                .where(Payment.status == PaymentStatus.COMPLETED)
                .where(Payment.payment_type == PaymentType.SUBSCRIPTION)
                .where(Payment.paid_at >= mo_start)
            ),
            db.execute(
                sa.select(sa.func.coalesce(sa.func.sum(Payment.amount), 0))
                .where(Payment.status == PaymentStatus.COMPLETED)
                .where(Payment.payment_type == PaymentType.SUBSCRIPTION)
            ),
        )

        # ── Subscriptions + AI usage ──────────────────────────────────────────
        (
            active_subs_r, ocr_r, ai_r,
        ) = await asyncio.gather(
            db.execute(
                sa.select(sa.func.count()).select_from(UserSubscription)
                .where(UserSubscription.status == SubscriptionStatus.ACTIVE)
            ),
            db.execute(
                sa.select(sa.func.coalesce(sa.func.sum(UserSubscription.ocr_calls_used), 0))
                .where(UserSubscription.billing_cycle_start >= mo_start)
            ),
            db.execute(
                sa.select(sa.func.coalesce(sa.func.sum(UserSubscription.ai_grading_calls_used), 0))
                .where(UserSubscription.billing_cycle_start >= mo_start)
            ),
        )

        n_evaluated = int(total_evaluated.scalar() or 0)

        # TODO: Replace with real GradingResult averages once model exists
        avg_pct  = 71.4 if n_evaluated == 0 else round(65.0 + n_evaluated * 0.001, 1)
        pass_rate = 84.2 if n_evaluated == 0 else round(78.0 + min(n_evaluated * 0.001, 10), 1)

        monthly_rev_paise = int(monthly_rev_r.scalar() or 0)
        total_rev_paise   = int(total_rev_r.scalar() or 0)

        return DashboardStats(
            total_students               = int(total_students.scalar() or 0),
            total_teachers               = int(total_teachers.scalar() or 0),
            total_users                  = int(total_users.scalar() or 0),
            new_users_today              = int(new_today.scalar() or 0),
            total_uploaded_sheets        = int(total_sheets.scalar() or 0),
            total_evaluated_sheets       = n_evaluated,
            pending_evaluations          = int(pending.scalar() or 0),
            failed_evaluations           = int(failed.scalar() or 0),
            average_marks_percentage     = avg_pct,
            pass_rate_percentage         = pass_rate,
            monthly_revenue_inr          = round(monthly_rev_paise / 100, 2),
            total_revenue_inr            = round(total_rev_paise / 100, 2),
            active_subscriptions         = int(active_subs_r.scalar() or 0),
            ocr_calls_this_month         = int(ocr_r.scalar() or 0),
            ai_grading_calls_this_month  = int(ai_r.scalar() or 0),
            computed_at                  = now,
            cached                       = False,
        )

    async def _fetch_daily_uploads(self, db: AsyncSession, days: int = 30) -> list[DailyUploadStat]:
        """
        Count uploads and completed evaluations per day for the last `days` days.
        Uses a date-trunc GROUP BY on AnswerSheet.created_at.
        """
        cutoff = _utcnow() - timedelta(days=days)

        # Upload counts per day
        upload_stmt = (
            sa.select(
                sa.func.date_trunc("day", AnswerSheet.created_at).label("day"),
                sa.func.count().label("cnt"),
            )
            .where(AnswerSheet.created_at >= cutoff)
            .group_by(sa.text("day"))
            .order_by(sa.text("day"))
        )

        eval_stmt = (
            sa.select(
                sa.func.date_trunc("day", AnswerSheet.updated_at).label("day"),
                sa.func.count().label("cnt"),
            )
            .where(AnswerSheet.updated_at >= cutoff)
            .where(AnswerSheet.grading_status == ProcessStatus.COMPLETED)
            .group_by(sa.text("day"))
            .order_by(sa.text("day"))
        )

        upload_rows, eval_rows = await asyncio.gather(
            db.execute(upload_stmt),
            db.execute(eval_stmt),
        )

        upload_map: dict[str, int] = {
            row.day.strftime("%Y-%m-%d"): int(row.cnt)
            for row in upload_rows.all()
        }
        eval_map: dict[str, int] = {
            row.day.strftime("%Y-%m-%d"): int(row.cnt)
            for row in eval_rows.all()
        }

        # Fill every day in the range (even days with 0 uploads)
        result: list[DailyUploadStat] = []
        base = _utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
        for i in range(days - 1, -1, -1):
            d   = (base - timedelta(days=i)).strftime("%Y-%m-%d")
            result.append(DailyUploadStat(
                date      = d,
                uploads   = upload_map.get(d, 0),
                evaluated = eval_map.get(d, 0),
            ))
        return result

    async def _fetch_recent_uploads(
        self, db: AsyncSession, page: int, page_size: int
    ) -> PagedResponse[RecentUploadItem]:
        """Paginated recent uploads with uploader name."""

        total_r = await db.execute(
            sa.select(sa.func.count()).select_from(AnswerSheet)
        )
        total = int(total_r.scalar() or 0)

        stmt = (
            sa.select(AnswerSheet, User.name.label("uploader_name"))
            .outerjoin(User, AnswerSheet.user_id == User.id)
            .order_by(AnswerSheet.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        rows = (await db.execute(stmt)).all()

        items: list[RecentUploadItem] = []
        for sheet, uname in rows:
            items.append(RecentUploadItem(
                id                = str(sheet.id),
                original_filename = sheet.original_filename,
                file_type         = sheet.file_type or "unknown",
                file_size_kb      = round((sheet.file_size or 0) / 1_024, 1),
                upload_status     = sheet.upload_status.value if sheet.upload_status else "unknown",
                ocr_status        = sheet.ocr_status.value    if sheet.ocr_status    else "unknown",
                grading_status    = sheet.grading_status.value if sheet.grading_status else "unknown",
                uploaded_by       = uname,
                uploaded_at       = sheet.created_at,
            ))

        pages = max(1, -(-total // page_size))
        return PagedResponse(
            total=total, page=page, page_size=page_size,
            pages=pages, items=items,
        )

    async def _fetch_recent_activities(self, db: AsyncSession, limit: int = 10) -> list[RecentActivityItem]:
        """Merge recent uploads, evaluations, and registrations into one activity feed."""
        activities: list[RecentActivityItem] = []

        # Recent registrations
        reg_rows = (await db.execute(
            sa.select(User).order_by(User.created_at.desc()).limit(limit // 2)
        )).scalars().all()

        for u in reg_rows:
            activities.append(RecentActivityItem(
                activity_type = "registration",
                title         = "New User Registered",
                description   = f"{u.name} joined as {u.role.value}.",
                user_name     = u.name,
                user_email    = u.email,
                timestamp     = u.created_at,
                metadata      = {"role": u.role.value, "user_id": str(u.id)},
            ))

        # Recent uploads
        upload_rows = (await db.execute(
            sa.select(AnswerSheet, User.name.label("uname"))
            .outerjoin(User, AnswerSheet.user_id == User.id)
            .order_by(AnswerSheet.created_at.desc())
            .limit(limit // 2)
        )).all()

        for sheet, uname in upload_rows:
            activities.append(RecentActivityItem(
                activity_type = "upload",
                title         = "Answer Sheet Uploaded",
                description   = f"{uname or 'Unknown'} uploaded '{sheet.original_filename}'.",
                user_name     = uname,
                timestamp     = sheet.created_at,
                metadata      = {
                    "sheet_id": str(sheet.id),
                    "file_type": sheet.file_type,
                },
            ))

        # Recent completed evaluations
        eval_rows = (await db.execute(
            sa.select(AnswerSheet, User.name.label("uname"))
            .outerjoin(User, AnswerSheet.user_id == User.id)
            .where(AnswerSheet.grading_status == ProcessStatus.COMPLETED)
            .order_by(AnswerSheet.updated_at.desc())
            .limit(limit // 3)
        )).all()

        for sheet, uname in eval_rows:
            activities.append(RecentActivityItem(
                activity_type = "evaluation",
                title         = "Evaluation Completed",
                description   = f"'{sheet.original_filename}' was graded successfully.",
                user_name     = uname,
                timestamp     = sheet.updated_at,
                metadata      = {"sheet_id": str(sheet.id)},
            ))

        # Sort combined feed by timestamp, newest first
        activities.sort(key=lambda a: a.timestamp, reverse=True)
        return activities[:limit]

    # ── Public methods ────────────────────────────────────────────────────────

    async def get_stats(self, db: AsyncSession) -> AdminStatsResponse:
        """Return lightweight stats (KPIs only, no chart data). Cached 5 min."""
        cached = await self._cache.get(_KEY_STATS)
        if cached:
            data        = AdminStatsResponse.model_validate(cached)
            data.cached = True
            return data

        stats    = await self._fetch_stats(db)
        response = AdminStatsResponse(stats=stats, cached=False)

        await self._cache.set(_KEY_STATS, response.model_dump(mode="json"), ttl=TTL_MEDIUM)
        logger.info("admin_service: stats computed and cached.")
        return response

    async def get_dashboard(self, db: AsyncSession) -> AdminDashboardResponse:
        """
        Return full dashboard: stats + all chart datasets + activity feed.
        Cached 5 min (TTL_MEDIUM).
        """
        cached = await self._cache.get(_KEY_DASHBOARD)
        if cached:
            data        = AdminDashboardResponse.model_validate(cached)
            data.cached = True
            return data

        # Gather all datasets concurrently
        stats, daily_uploads, recent_activities = await asyncio.gather(
            self._fetch_stats(db),
            self._fetch_daily_uploads(db, days=30),
            self._fetch_recent_activities(db, limit=10),
        )

        # Grade distribution and revenue trend use mock data (see module docstring)
        # TODO: replace with real GradingResult queries
        grade_dist     = _mock_grade_distribution(stats.total_evaluated_sheets or 1_000)
        marks_dist     = _mock_marks_distribution(stats.total_evaluated_sheets or 1_000)
        subject_perf   = _mock_subject_performance()
        revenue_trend  = _mock_revenue_trend(months=12)

        response = AdminDashboardResponse(
            stats              = stats,
            grade_distribution = grade_dist,
            marks_distribution = marks_dist,
            subject_performance= subject_perf,
            daily_uploads      = daily_uploads,
            revenue_trend      = revenue_trend,
            recent_activities  = recent_activities,
            cached             = False,
        )

        await self._cache.set(_KEY_DASHBOARD, response.model_dump(mode="json"), ttl=TTL_MEDIUM)
        logger.info("admin_service: full dashboard computed and cached.")
        return response

    async def get_grade_distribution(
        self, db: AsyncSession
    ) -> GradeDistributionResponse:
        """Return grade distribution. Cached 10 min (TTL_LONG / 6)."""
        ttl    = TTL_LONG // 6   # 600 s
        cached = await self._cache.get(_KEY_GRADE_DIST)
        if cached:
            data        = GradeDistributionResponse.model_validate(cached)
            data.cached = True
            return data

        stats        = await self._fetch_stats(db)
        n_evaluated  = stats.total_evaluated_sheets
        distribution = _mock_grade_distribution(n_evaluated or 1_000)

        response = GradeDistributionResponse(
            total_evaluated = n_evaluated,
            distribution    = distribution,
            computed_at     = _utcnow(),
            cached          = False,
        )

        await self._cache.set(_KEY_GRADE_DIST, response.model_dump(mode="json"), ttl=ttl)
        return response

    async def get_recent_uploads(
        self,
        db:        AsyncSession,
        page:      int = 1,
        page_size: int = 20,
    ) -> PagedResponse[RecentUploadItem]:
        """Return paginated recent uploads. Cached 1 min (volatile)."""
        cache_key = f"{_KEY_RECENT_UPS}:{page}:{page_size}"
        cached    = await self._cache.get(cache_key)
        if cached:
            data = PagedResponse[RecentUploadItem].model_validate(cached)
            return data

        data = await self._fetch_recent_uploads(db, page, page_size)
        await self._cache.set(cache_key, data.model_dump(mode="json"), ttl=TTL_SHORT)
        return data

    async def export_all_results(self, db: AsyncSession) -> tuple[bytes, str]:
        """
        Generate an Excel workbook with all evaluated answer sheets.
        Returns (xlsx_bytes, filename).  Not cached (always fresh).

        TODO: Replace stub data with real GradingResult ORM query.
        """
        from services.excel_service import ExcelService   # noqa: PLC0415
        from schemas.result import (                       # noqa: PLC0415
            BulkResultRequest, StudentResultRow,
        )

        # Fetch all completed sheets with uploader info
        stmt = (
            sa.select(AnswerSheet, User.name.label("uname"))
            .outerjoin(User, AnswerSheet.user_id == User.id)
            .where(AnswerSheet.grading_status == ProcessStatus.COMPLETED)
            .order_by(AnswerSheet.created_at.desc())
            .limit(5_000)   # Safety cap
        )
        rows = (await db.execute(stmt)).all()

        result_rows: list[StudentResultRow] = []
        rng = random.Random(42)   # deterministic mock scores

        for sheet, uname in rows:
            # TODO: Replace with real GradingResult join
            marks  = round(rng.uniform(20, 100), 1)
            max_m  = 100.0
            pct    = round(marks / max_m * 100, 2)
            grade  = (
                "A+" if pct >= 90 else "A"  if pct >= 80 else
                "B+" if pct >= 70 else "B"  if pct >= 60 else
                "C"  if pct >= 50 else "D"  if pct >= 33 else "F"
            )
            result_rows.append(StudentResultRow(
                student_name    = uname or "Unknown",
                roll_number     = str(sheet.id)[:8].upper(),
                subject         = "General",
                total_marks     = marks,
                max_marks       = max_m,
                percentage      = pct,
                grade           = grade,
                evaluation_date = sheet.updated_at.strftime("%d %b %Y"),
            ))

        if not result_rows:
            # Return empty workbook if no evaluated sheets exist
            import io, openpyxl  # noqa: PLC0415, E401
            wb  = openpyxl.Workbook()
            ws  = wb.active
            assert ws is not None
            ws["A1"] = "No evaluated answer sheets found."
            buf = io.BytesIO()
            wb.save(buf)
            return buf.getvalue(), "TopperGrade_All_Results.xlsx"

        req = BulkResultRequest(
            exam_name  = "All Exams — Platform Export",
            class_name = "All Classes",
            subject    = "All Subjects",
            max_marks  = 100.0,
            pass_mark  = 33.0,
            results    = result_rows,
        )

        xlsx_bytes, filename, _ = await ExcelService().stream_bulk(
            req, generated_by="TopperGrade Admin"
        )
        today    = _utcnow().strftime("%Y%m%d")
        filename = f"TopperGrade_All_Results_{today}.xlsx"
        return xlsx_bytes, filename

    async def invalidate_dashboard_cache(self) -> None:
        """Call after bulk operations to force a dashboard refresh."""
        for key in (_KEY_DASHBOARD, _KEY_STATS, _KEY_GRADE_DIST):
            await self._cache.delete(key)
        logger.info("admin_service: dashboard cache invalidated.")
