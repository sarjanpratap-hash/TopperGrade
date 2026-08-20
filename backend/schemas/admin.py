"""
schemas/admin.py

Pydantic v2 response schemas for the TopperGrade Admin Dashboard module.

All schemas are read-only (no mutation endpoints here — mutations use
inline dict responses in api/admin.py for simplicity).

Schema groups
-------------
1. Core Stats      — DashboardStats, SystemHealth
2. Grade/Marks     — GradeDistributionItem, MarksDistributionItem
3. Performance     — SubjectPerformance, DailyUploadStat, RevenueTrendPoint
4. Activities      — RecentActivityItem, RecentUploadItem
5. Aggregates      — AdminDashboardResponse, AdminStatsResponse
6. Pagination      — PagedResponse (generic wrapper)
7. Export          — ExportAllResultsRow (row in the all-results xlsx)
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Generic, Optional, TypeVar

from pydantic import BaseModel, ConfigDict, Field


# ─── Shared config ────────────────────────────────────────────────────────────

class _Base(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        populate_by_name=True,
        str_strip_whitespace=True,
    )


# ─── Generic pagination wrapper ───────────────────────────────────────────────

T = TypeVar("T")


class PagedResponse(_Base, Generic[T]):
    """Generic paginated response wrapper."""

    total:     Annotated[int,    Field(ge=0, description="Total matching records.")]
    page:      Annotated[int,    Field(ge=1, description="Current page number.")]
    page_size: Annotated[int,    Field(ge=1, description="Items per page.")]
    pages:     Annotated[int,    Field(ge=1, description="Total number of pages.")]
    items:     list[T]


# ═══════════════════════════════════════════════════════════════════════════════
# 1.  CORE STATS
# ═══════════════════════════════════════════════════════════════════════════════

class DashboardStats(_Base):
    """
    Platform-wide KPI block returned inside AdminDashboardResponse.

    Covers users, answer sheets, evaluations, revenue, and AI usage.
    """

    # ── Users ─────────────────────────────────────────────────────────────────
    total_students: Annotated[
        int, Field(ge=0, description="Registered students.", examples=[1_240]),
    ]
    total_teachers: Annotated[
        int, Field(ge=0, description="Registered teachers.", examples=[48]),
    ]
    total_users: Annotated[
        int, Field(ge=0, description="All registered users.", examples=[1_290]),
    ]
    new_users_today: Annotated[
        int, Field(ge=0, description="New registrations in the last 24 hours.", examples=[12]),
    ]

    # ── Answer sheets ─────────────────────────────────────────────────────────
    total_uploaded_sheets: Annotated[
        int, Field(ge=0, description="Total answer sheets uploaded.", examples=[8_400]),
    ]
    total_evaluated_sheets: Annotated[
        int, Field(ge=0, description="Sheets with AI grading completed.", examples=[7_950]),
    ]
    pending_evaluations: Annotated[
        int, Field(ge=0, description="Sheets waiting for OCR or grading.", examples=[450]),
    ]
    failed_evaluations: Annotated[
        int, Field(ge=0, description="Sheets where processing failed.", examples=[38]),
    ]

    # ── Performance ───────────────────────────────────────────────────────────
    average_marks_percentage: Annotated[
        float,
        Field(ge=0.0, le=100.0, description="Platform-wide average score %.", examples=[71.4]),
    ]
    pass_rate_percentage: Annotated[
        float,
        Field(ge=0.0, le=100.0, description="Percentage of students who passed.", examples=[84.2]),
    ]

    # ── Revenue ───────────────────────────────────────────────────────────────
    monthly_revenue_inr: Annotated[
        float, Field(ge=0, description="Subscription revenue this month (INR).", examples=[148_750.0]),
    ]
    total_revenue_inr: Annotated[
        float, Field(ge=0, description="Cumulative revenue since launch (INR).", examples=[1_240_000.0]),
    ]
    active_subscriptions: Annotated[
        int, Field(ge=0, description="Currently active paid subscriptions.", examples=[320]),
    ]

    # ── AI usage ──────────────────────────────────────────────────────────────
    ocr_calls_this_month: Annotated[
        int, Field(ge=0, description="OCR API calls made this month.", examples=[4_800]),
    ]
    ai_grading_calls_this_month: Annotated[
        int, Field(ge=0, description="AI grading calls made this month.", examples=[4_750]),
    ]

    computed_at: Annotated[
        datetime,
        Field(description="UTC timestamp when these stats were computed."),
    ]
    cached: Annotated[
        bool,
        Field(default=False, description="True when this response was served from Redis cache."),
    ]


# ═══════════════════════════════════════════════════════════════════════════════
# 2.  GRADE & MARKS DISTRIBUTION
# ═══════════════════════════════════════════════════════════════════════════════

class GradeDistributionItem(_Base):
    """Count of students who achieved each letter grade."""

    grade: Annotated[
        str,
        Field(description="Letter grade label.", examples=["A+"]),
    ]
    count: Annotated[
        int,
        Field(ge=0, description="Number of students who received this grade.", examples=[145]),
    ]
    percentage: Annotated[
        float,
        Field(ge=0.0, le=100.0, description="Share of total evaluated students.", examples=[18.3]),
    ]
    color: Annotated[
        str,
        Field(description="Hex color for chart rendering.", examples=["#059669"]),
    ]


class GradeDistributionResponse(_Base):
    """
    Full grade distribution returned by GET /admin/grade-distribution.

    Example
    -------
    {
        "total_evaluated": 793,
        "distribution": [
            { "grade": "A+", "count": 145, "percentage": 18.3, "color": "#059669" },
            ...
        ],
        "computed_at": "2026-06-24T...",
        "cached": true
    }
    """

    total_evaluated: int
    distribution: list[GradeDistributionItem]
    computed_at:  datetime
    cached:       bool = False


class MarksDistributionBucket(_Base):
    """One bucket in a marks histogram (for chart rendering)."""

    range_label: Annotated[str,   Field(examples=["70–80"])]
    min_pct:     Annotated[float, Field(ge=0.0)]
    max_pct:     Annotated[float, Field(le=100.0)]
    count:       Annotated[int,   Field(ge=0)]


# ═══════════════════════════════════════════════════════════════════════════════
# 3.  PERFORMANCE TRENDS
# ═══════════════════════════════════════════════════════════════════════════════

class SubjectPerformance(_Base):
    """Per-subject aggregate statistics."""

    subject:          str
    total_students:   int
    average_marks:    float
    pass_percentage:  float
    top_grade:        str   # most common grade for this subject


class DailyUploadStat(_Base):
    """Number of answer sheets uploaded each day — used for the upload trend chart."""

    date:    Annotated[str, Field(description="Date label: YYYY-MM-DD.", examples=["2026-06-24"])]
    uploads: Annotated[int, Field(ge=0, description="Answer sheets uploaded on this date.")]
    evaluated: Annotated[int, Field(ge=0, description="Sheets that completed evaluation on this date.")]


class RevenueTrendPoint(_Base):
    """Monthly revenue data point for the revenue trend chart."""

    month:       Annotated[str,   Field(description="Month label: YYYY-MM.", examples=["2026-06"])]
    revenue_inr: Annotated[float, Field(ge=0, description="Total subscription revenue for this month (INR).")]
    subscribers: Annotated[int,   Field(ge=0, description="Active subscriptions at month end.")]


# ═══════════════════════════════════════════════════════════════════════════════
# 4.  RECENT ACTIVITIES
# ═══════════════════════════════════════════════════════════════════════════════

class RecentActivityItem(_Base):
    """A single recent event shown in the activity feed."""

    activity_type: Annotated[
        str,
        Field(
            description="Type of activity.",
            examples=["upload", "evaluation", "registration", "payment"],
        ),
    ]
    title:       str
    description: str
    user_name:   Optional[str] = None
    user_email:  Optional[str] = None
    timestamp:   datetime
    metadata:    dict = Field(default_factory=dict)


class RecentUploadItem(_Base):
    """One row in the recent uploads list (GET /admin/recent-uploads)."""

    id:                str
    original_filename: str
    file_type:         str
    file_size_kb:      float
    upload_status:     str
    ocr_status:        str
    grading_status:    str
    uploaded_by:       Optional[str] = None   # user name
    uploaded_at:       datetime


# ═══════════════════════════════════════════════════════════════════════════════
# 5.  TOP-LEVEL AGGREGATE RESPONSES
# ═══════════════════════════════════════════════════════════════════════════════

class AdminDashboardResponse(_Base):
    """
    Complete admin dashboard payload returned by GET /admin/dashboard.

    Contains all KPIs, charts, activities, and trends in one response
    to minimise round-trips for the dashboard page load.

    Example structure
    -----------------
    {
        "stats": { ... },
        "grade_distribution": [ ... ],
        "marks_distribution": [ ... ],
        "subject_performance": [ ... ],
        "daily_uploads": [ ... ],        # last 30 days
        "revenue_trend": [ ... ],        # last 12 months
        "recent_activities": [ ... ],    # last 10 events
        "cached": false
    }
    """

    stats:               DashboardStats
    grade_distribution:  list[GradeDistributionItem]
    marks_distribution:  list[MarksDistributionBucket]
    subject_performance: list[SubjectPerformance]
    daily_uploads:       list[DailyUploadStat]
    revenue_trend:       list[RevenueTrendPoint]
    recent_activities:   list[RecentActivityItem]
    cached:              bool = False


class AdminStatsResponse(_Base):
    """
    Lightweight stats-only payload for GET /admin/stats.
    Faster than the full dashboard since it skips chart data.
    """

    stats:    DashboardStats
    cached:   bool = False
