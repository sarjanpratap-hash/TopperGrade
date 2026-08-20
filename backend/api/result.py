"""
api/result.py

FastAPI router for the TopperGrade Excel Result Generator.
Prefix: /api/v1/results   Tag: Results

Endpoints
---------
GET  /results/export           — download class result sheet (query params)
POST /results/export/bulk      — download result sheet from inline data
GET  /results/health           — service readiness probe (no auth required)

Design note
-----------
GET  /results/export         — quick download for an entire class by query params.
                               Currently returns sample data; wire _mock_rows() to
                               a real DB query when ORM models are available.
POST /results/export/bulk    — accepts StudentResultRow list directly; designed for
                               the post-evaluation workflow (evaluation engine output
                               → immediate Excel download, no DB round-trip).

Security
--------
All download endpoints require a valid JWT Bearer token.
Any authenticated role (TEACHER, STUDENT, ADMIN) is accepted.

Rate limiting
-------------
Reuses `export_limiter` (20 req / 60 s per user) — openpyxl rendering is
CPU-bound but much lighter than the evaluation or OCR engines.
"""

from __future__ import annotations

import logging
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from fastapi.responses import StreamingResponse

from core.rate_limit import export_limiter
from models.user import User
from schemas.result import (
    BulkResultRequest,
    ResultExportParams,
    ResultFormat,
    ResultSortField,
)
from services.auth_service import get_current_user
from services.excel_service import ExcelService

logger = logging.getLogger("toppergrade.api.result")

# ─── Router ───────────────────────────────────────────────────────────────────

router = APIRouter(
    prefix="/results",
    tags=["Results"],
    responses={
        401: {"description": "Authentication required."},
        429: {"description": "Rate limit exceeded — try again later."},
    },
)

CurrentUser = Annotated[User, Depends(get_current_user)]


# ═══════════════════════════════════════════════════════════════════════════════
# GET /export  — Class-level result export via query params
# ═══════════════════════════════════════════════════════════════════════════════

@router.get(
    "/export",
    status_code=status.HTTP_200_OK,
    summary="Download class result sheet (Excel or CSV)",
    description="""
Export an entire class result sheet as a downloadable **Excel (.xlsx)** or
**CSV (.csv)** file.

### Columns

| Column           | Description                              |
|------------------|------------------------------------------|
| Rank             | Class rank (1 = highest marks)           |
| Student Name     | Full name of the student                 |
| Roll Number      | Unique roll / registration number        |
| Class            | Class or batch name                      |
| Subject          | Subject / paper name                     |
| Total Marks      | Marks awarded                            |
| Max Marks        | Maximum marks available                  |
| Percentage       | Score as a percentage                    |
| Grade            | Letter grade (A+, A, B+, B, C, D, F)    |
| Pass / Fail      | Derived from `pass_mark` threshold       |
| Evaluation Date  | Date the AI evaluation was run           |
| Feedback         | AI feedback comment (if requested)       |

### Excel workbook

The `.xlsx` export contains **two sheets**:
- **Results** — the full student table with colour-coded grades and pass/fail.
- **Summary** — aggregate stats (avg, highest, lowest, pass %) and a grade
  distribution bar chart.

### Usage

```
GET /api/v1/results/export?exam_name=Unit+Test+1&class_name=Class+10+A&subject=Science&format=xlsx
```

> **Note:** Currently returns sample data.  Replace `_mock_rows()` in
> `services/excel_service.py` with a real DB query once the ORM models are wired.
""",
    response_class=StreamingResponse,
    responses={
        200: {
            "description": "Result file ready for download.",
            "content": {
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": {},
                "text/csv": {},
            },
        },
    },
)
async def export_class_results(
    current_user: CurrentUser,
    _rate: None = Depends(export_limiter),
    exam_name: str = Query(
        default="Sample Exam",
        description="Exam or test name.",
        examples=["Unit Test 1"],
    ),
    class_name: str = Query(
        default="Class 10 A",
        description="Class or batch identifier.",
        examples=["Class 10 A"],
    ),
    subject: str = Query(
        default="Science",
        description="Subject name.",
        examples=["Science"],
    ),
    format: ResultFormat = Query(
        default=ResultFormat.XLSX,
        description="Output format: **xlsx** (default) or **csv**.",
    ),
    pass_mark: float = Query(
        default=33.0,
        ge=1.0,
        le=100.0,
        description="Minimum percentage to be counted as Pass (default 33 %).",
    ),
    include_feedback: bool = Query(
        default=True,
        description="Include the AI feedback column in the export.",
    ),
    sort_by: ResultSortField = Query(
        default=ResultSortField.RANK,
        description="Column to sort rows by.",
    ),
    sort_desc: bool = Query(
        default=False,
        description="Set `true` to sort in descending order.",
    ),
) -> StreamingResponse:
    """Download a class-level result sheet using query parameters."""

    params = ResultExportParams(
        exam_name        = exam_name,
        class_name       = class_name,
        subject          = subject,
        format           = format,
        pass_mark        = pass_mark,
        include_feedback = include_feedback,
        sort_by          = sort_by,
        sort_desc        = sort_desc,
    )

    generated_by = getattr(current_user, "name", str(current_user.id))

    logger.info(
        "export_class_results: user=%s exam=%r class=%r format=%s",
        current_user.id, exam_name, class_name, format.value,
    )

    service = ExcelService()
    file_bytes, filename, content_type = await service.stream_class(
        params, generated_by=generated_by
    )

    return StreamingResponse(
        content   = iter([file_bytes]),
        media_type= content_type,
        headers   = {
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Content-Length":      str(len(file_bytes)),
            "X-Exam-Name":         exam_name,
            "X-Class-Name":        class_name,
            "X-Total-Students":    str(0),     # updated after DB wiring
        },
    )


# ═══════════════════════════════════════════════════════════════════════════════
# POST /export/bulk  — Direct data export
# ═══════════════════════════════════════════════════════════════════════════════

@router.post(
    "/export/bulk",
    status_code=status.HTTP_200_OK,
    summary="Generate result sheet from evaluation data (Excel or CSV)",
    description="""
Accept a list of student results directly and return a downloadable Excel or
CSV file immediately — **no database lookup required**.

This endpoint is designed for the post-evaluation workflow:

```
POST /evaluation/evaluate  →  EvaluationResponse
        │
        ▼
POST /results/export/bulk  (with student results)  →  .xlsx download
```

### Request body

```json
{
    "exam_name":    "Unit Test 1",
    "class_name":   "Class 10 A",
    "subject":      "Science",
    "max_marks":    50,
    "pass_mark":    33.0,
    "format":       "xlsx",
    "include_feedback": true,
    "results": [
        {
            "student_name":    "Aarav Sharma",
            "roll_number":     "R10001",
            "subject":         "Science",
            "total_marks":     42.5,
            "max_marks":       50.0,
            "percentage":      85.0,
            "grade":           "A",
            "evaluation_date": "24 Jun 2026",
            "feedback":        "Excellent — strong conceptual understanding."
        }
    ]
}
```

### Excel workbook

The `.xlsx` export contains **two sheets**:
- **Results** — full student table, colour-coded grades + pass/fail.
- **Summary** — aggregate stats + grade distribution bar chart.

### CSV

A UTF-8 BOM CSV (`.csv`) is returned when `"format": "csv"`.
The BOM prefix ensures correct encoding detection when opened directly in Excel.
""",
    response_class=StreamingResponse,
    responses={
        200: {
            "description": "Result file ready for download.",
            "content": {
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": {
                    "example": "Binary Excel file content"
                },
                "text/csv": {
                    "example": "Rank,Student Name,Roll Number,...\\n1,Aarav Sharma,R10001,..."
                },
            },
        },
        422: {"description": "Validation error in the request body."},
    },
)
async def export_bulk_results(
    payload:      BulkResultRequest,
    current_user: CurrentUser,
    _rate: None = Depends(export_limiter),
) -> StreamingResponse:
    """
    Generate and immediately stream a result sheet from inline student data.

    Accepts the output of the evaluation engine directly.
    """
    generated_by = getattr(current_user, "name", str(current_user.id))

    logger.info(
        "export_bulk_results: user=%s exam=%r students=%d format=%s",
        current_user.id,
        payload.exam_name,
        len(payload.results),
        payload.format.value,
    )

    service = ExcelService()
    file_bytes, filename, content_type = await service.stream_bulk(
        payload, generated_by=generated_by
    )

    return StreamingResponse(
        content   = iter([file_bytes]),
        media_type= content_type,
        headers   = {
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Content-Length":      str(len(file_bytes)),
            "X-Exam-Name":         payload.exam_name,
            "X-Class-Name":        payload.class_name,
            "X-Total-Students":    str(len(payload.results)),
        },
    )


# ═══════════════════════════════════════════════════════════════════════════════
# GET /health
# ═══════════════════════════════════════════════════════════════════════════════

@router.get(
    "/health",
    status_code=status.HTTP_200_OK,
    summary="Excel service readiness probe",
    include_in_schema=True,
    tags=["Results"],
)
async def result_health() -> dict:
    """
    Confirms openpyxl is importable and the service is ready.
    Does NOT generate a file.
    """
    engines: dict[str, str] = {}

    try:
        import openpyxl  # noqa: F401
        engines["openpyxl"] = f"available (v{openpyxl.__version__})"
    except ImportError:
        engines["openpyxl"] = "not installed"

    try:
        import pandas  # noqa: F401
        engines["pandas"] = f"available (v{pandas.__version__})"
    except ImportError:
        engines["pandas"] = "not installed (optional for this endpoint)"

    ready = engines.get("openpyxl", "").startswith("available")

    return {
        "status":  "ready" if ready else "degraded",
        "engines": engines,
    }
