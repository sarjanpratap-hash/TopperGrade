"""
backend/api/export.py

FastAPI router for exam result exports (Excel + CSV).

All routes are prefixed with /api/v1/export and tagged "Export".

Endpoints
---------
GET  /export/excel/{exam_id}   — download .xlsx workbook
GET  /export/csv/{exam_id}     — download .csv file

Security
--------
TEACHER and ADMIN roles are accepted.

Query parameters (all optional, injected via Depends)
------------------------------------------------------
  sort_by          rank | student_name | roll_number | marks | percentage | grade
  sort_order       asc | desc
  include_feedback true | false   (include AI feedback columns in the export)
  pass_mark        float 1–100    (minimum % to be counted as Pass — default 33)
"""

import logging
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse

from models.user import User, UserRole
from schemas.export import ExportQueryParams, SortField, SortOrder
from services.auth_service import get_current_user
from services.export_service import ExportService

logger = logging.getLogger(__name__)

# ─── Router ───────────────────────────────────────────────────────────────────

router = APIRouter(
    prefix="/export",
    tags=["Export"],
    responses={
        401: {
            "description": "Not authenticated.",
            "content": {"application/json": {"example": {"detail": "Not authenticated."}}},
        },
        403: {
            "description": "Insufficient permissions.",
            "content": {"application/json": {"example": {"detail": "Teachers and Admins only."}}},
        },
        404: {
            "description": "Exam not found or no graded results available.",
            "content": {"application/json": {"example": {"detail": "No graded results found for this exam."}}},
        },
    },
)

# ─── Auth dependency ──────────────────────────────────────────────────────────

CurrentUser = Annotated[User, Depends(get_current_user)]


def _require_teacher(current_user: CurrentUser) -> User:
    if current_user.role not in (UserRole.TEACHER, UserRole.ADMIN):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only teachers and admins can export results.",
        )
    return current_user


TeacherUser = Annotated[User, Depends(_require_teacher)]


# ─── Query params dependency ──────────────────────────────────────────────────


def _export_params(
    sort_by:          SortField = Query(default=SortField.RANK,  description="Column to sort rows by."),
    sort_order:       SortOrder = Query(default=SortOrder.ASC,   description="asc or desc."),
    include_feedback: bool      = Query(default=True,            description="Include AI feedback columns."),
    pass_mark:        float     = Query(default=33.0, ge=1.0, le=100.0,
                                        description="Minimum percentage to count as Pass (default 33%)."),
) -> ExportQueryParams:
    return ExportQueryParams(
        sort_by=sort_by,
        sort_order=sort_order,
        include_feedback=include_feedback,
        pass_mark=pass_mark,
    )


ExportParams = Annotated[ExportQueryParams, Depends(_export_params)]


# ═══════════════════════════════════════════════════════════════════════════════
# ENDPOINTS
# ═══════════════════════════════════════════════════════════════════════════════


@router.get(
    "/excel/{exam_id}",
    summary="Export exam results as Excel (.xlsx)",
    description="""
Downloads a multi-sheet Excel workbook for the specified exam.

**Workbook structure:**

| Sheet | Content |
|-------|---------|
| Results | One row per student with conditional formatting |
| Analytics | Summary stats (avg, high, low, pass %) |
| Grade Distribution | Grade counts + bar chart |
| Info | Export metadata |

**Conditional formatting:**
- Grade cells are colour-coded (green → red).
- Pass/Fail cells are green/red.
- Percentage column uses a traffic-light colour.
- Alternating row shading for readability.

Returns a streaming `application/vnd.openxmlformats-officedocument.spreadsheetml.sheet`
response with `Content-Disposition: attachment`.
""",
    responses={
        200: {
            "description": "Excel file stream.",
            "content": {"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": {}},
        },
    },
)
async def export_excel(
    exam_id:      uuid.UUID,
    current_user: TeacherUser,
    params:       ExportParams,
) -> StreamingResponse:
    logger.info(
        "export_excel: teacher_id=%s exam_id=%s sort_by=%s include_feedback=%s",
        current_user.id, exam_id, params.sort_by, params.include_feedback,
    )

    try:
        xlsx_bytes, filename, mime = await ExportService().stream_excel(
            exam_id      = exam_id,
            params       = params,
            generated_by = current_user.name,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("export_excel failed: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to generate Excel export. Please try again.",
        ) from exc

    return StreamingResponse(
        content=iter([xlsx_bytes]),
        media_type=mime,
        headers={
            "Content-Disposition":    f'attachment; filename="{filename}"',
            "Content-Length":         str(len(xlsx_bytes)),
            "X-Export-Rows":          str(len(xlsx_bytes)),   # approximate; overridden if needed
            "Cache-Control":          "no-store",
        },
    )


@router.get(
    "/csv/{exam_id}",
    summary="Export exam results as CSV",
    description="""
Downloads a UTF-8 CSV file (with BOM for Excel compatibility) for the
specified exam.

Each row represents one student.  Columns:

```
Rank, Student Name, Roll Number, Class, Exam Name, Subject, Exam Date,
Marks, Max Marks, Percentage, Grade, Pass/Fail, Status
[, Strengths, Weaknesses, Suggestions, Teacher Comment]  ← when include_feedback=true
```

Returns a streaming `text/csv` response with `Content-Disposition: attachment`.
""",
    responses={
        200: {
            "description": "CSV file stream.",
            "content": {"text/csv": {}},
        },
    },
)
async def export_csv(
    exam_id:      uuid.UUID,
    current_user: TeacherUser,
    params:       ExportParams,
) -> StreamingResponse:
    logger.info(
        "export_csv: teacher_id=%s exam_id=%s sort_by=%s",
        current_user.id, exam_id, params.sort_by,
    )

    try:
        csv_bytes, filename, mime = await ExportService().stream_csv(
            exam_id      = exam_id,
            params       = params,
            generated_by = current_user.name,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("export_csv failed: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to generate CSV export. Please try again.",
        ) from exc

    return StreamingResponse(
        content=iter([csv_bytes]),
        media_type=mime,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Content-Length":      str(len(csv_bytes)),
            "Cache-Control":       "no-store",
        },
    )
