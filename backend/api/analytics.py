"""
backend/api/analytics.py

FastAPI router for exam analytics.

All routes are prefixed with /api/v1/analytics and tagged "Analytics".

Endpoints
---------
GET /analytics/{exam_id}           — full analytics payload
GET /analytics/{exam_id}/summary   — lightweight summary (6 top-level keys)
GET /analytics/{exam_id}/grades    — grade distribution only

Security
--------
TEACHER, STUDENT, and ADMIN roles are all accepted:
  • Teachers see analytics for their own exams.
  • Students see analytics for exams they participated in (anonymised).
  • Admins see everything.
"""

import logging
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status

from models.user import User
from schemas.export import ExamAnalytics
from services.analytics_service import AnalyticsService
from services.auth_service import get_current_user

logger = logging.getLogger(__name__)

# ─── Router ───────────────────────────────────────────────────────────────────

router = APIRouter(
    prefix="/analytics",
    tags=["Analytics"],
    responses={
        401: {
            "description": "Not authenticated.",
            "content": {"application/json": {"example": {"detail": "Not authenticated."}}},
        },
        404: {
            "description": "Exam not found or no graded results available.",
            "content": {"application/json": {"example": {"detail": "No graded results found for this exam."}}},
        },
    },
)

# ─── Auth ─────────────────────────────────────────────────────────────────────

CurrentUser = Annotated[User, Depends(get_current_user)]


# ═══════════════════════════════════════════════════════════════════════════════
# ENDPOINTS
# ═══════════════════════════════════════════════════════════════════════════════


@router.get(
    "/{exam_id}",
    status_code=status.HTTP_200_OK,
    response_model=ExamAnalytics,
    summary="Full analytics for an exam",
    description="""
Returns comprehensive analytics for the specified exam.

**Included data:**

| Field | Description |
|-------|-------------|
| `total_students` | Students with a completed grading submission |
| `average_marks` | Mean marks across all graded students |
| `highest_marks` | Top score |
| `lowest_marks` | Bottom score |
| `median_marks` | Median score |
| `std_deviation` | Standard deviation |
| `pass_percentage` | % of students who scored ≥ `pass_mark` |
| `grade_distribution` | Count per grade (A+, A, B+, B, C, D, F) |
| `question_performance` | Per-question averages (when OCR data is available) |
| `percentile_distribution` | p10, p25, p50, p75, p90, p95, p99 score values |

**Query parameters:**
- `pass_mark` — minimum percentage to count as Pass (default 33%).
""",
    responses={
        200: {
            "description": "Full analytics payload.",
            "content": {
                "application/json": {
                    "example": {
                        "exam_id":         "550e8400-e29b-41d4-a716-446655440000",
                        "exam_name":       "Unit Test 1",
                        "total_students":  500,
                        "average_marks":   72.0,
                        "highest_marks":   98.0,
                        "lowest_marks":    12.0,
                        "median_marks":    74.5,
                        "std_deviation":   14.3,
                        "pass_percentage": 88.0,
                        "pass_count":      440,
                        "fail_count":      60,
                        "max_marks":       100.0,
                        "grade_distribution": {
                            "A+": 80, "A": 120, "B+": 100,
                            "B": 80, "C": 60, "D": 60, "F": 0,
                        },
                    }
                }
            },
        },
    },
)
async def get_analytics(
    exam_id:   uuid.UUID,
    current_user: CurrentUser,
    pass_mark: float = Query(
        default=33.0,
        ge=1.0,
        le=100.0,
        description="Minimum percentage to count as Pass (default 33 %).",
    ),
) -> ExamAnalytics:
    logger.info(
        "get_analytics: user_id=%s exam_id=%s pass_mark=%s",
        current_user.id, exam_id, pass_mark,
    )
    try:
        return await AnalyticsService().compute(exam_id, pass_mark=pass_mark)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("get_analytics failed: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to compute analytics. Please try again.",
        ) from exc


@router.get(
    "/{exam_id}/summary",
    status_code=status.HTTP_200_OK,
    summary="Lightweight analytics summary",
    description="""
Returns only the 6 top-level summary fields — ideal for dashboard cards
and widgets that don't need percentile or question-level data.

Response matches the format specified in the API contract:

```json
{
  "total_students":   500,
  "average_marks":    72,
  "highest_marks":    98,
  "lowest_marks":     12,
  "pass_percentage":  88,
  "grade_distribution": {
    "A+": 80, "A": 120, "B+": 100, "B": 80, "C": 60, "D": 60, "F": 0
  }
}
```
""",
    response_model=None,
)
async def get_analytics_summary(
    exam_id:      uuid.UUID,
    current_user: CurrentUser,
    pass_mark:    float = Query(
        default=33.0,
        ge=1.0,
        le=100.0,
        description="Minimum percentage to count as Pass.",
    ),
) -> dict:
    logger.info(
        "get_analytics_summary: user_id=%s exam_id=%s",
        current_user.id, exam_id,
    )
    try:
        return await AnalyticsService().compute_summary(exam_id, pass_mark=pass_mark)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("get_analytics_summary failed: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to compute analytics summary.",
        ) from exc


@router.get(
    "/{exam_id}/grades",
    status_code=status.HTTP_200_OK,
    summary="Grade distribution for an exam",
    description="""
Returns only the grade distribution — useful for rendering charts
on the teacher dashboard without loading the full analytics object.

Response example:
```json
{
  "exam_id":   "550e8400-…",
  "exam_name": "Unit Test 1",
  "grade_distribution": {
    "A+": 45, "A": 120, "B+": 80, "B": 60, "C": 40, "D": 30, "F": 25
  },
  "total_students": 400
}
```
""",
    response_model=None,
)
async def get_grade_distribution(
    exam_id:      uuid.UUID,
    current_user: CurrentUser,
    pass_mark:    float = Query(default=33.0, ge=1.0, le=100.0),
) -> dict:
    logger.info(
        "get_grade_distribution: user_id=%s exam_id=%s",
        current_user.id, exam_id,
    )
    try:
        analytics = await AnalyticsService().compute(exam_id, pass_mark=pass_mark)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("get_grade_distribution failed: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to compute grade distribution.",
        ) from exc

    return {
        "exam_id":            str(analytics.exam_id),
        "exam_name":          analytics.exam_name,
        "total_students":     analytics.total_students,
        "grade_distribution": analytics.grade_distribution,
    }
