"""
schemas/result.py

Pydantic v2 schemas for the TopperGrade Excel Result Generator.

Complements the existing `schemas/export.py` (which is exam-ID-driven and
requires a DB lookup). These schemas support the *direct-data* workflow:

    1. Run evaluation  →  EvaluationResponse
    2. Build results   →  list[StudentResultRow]
    3. POST /results/export/bulk  →  Downloadable .xlsx / .csv

Typical columns in the generated sheet
---------------------------------------
    Rank · Student Name · Roll Number · Class · Subject · Total Marks ·
    Max Marks · Percentage · Grade · Pass / Fail · Evaluation Date · Feedback

Query-param GET endpoint
------------------------
    GET /results/export?exam_name=…&class_name=…&subject=…&format=xlsx
"""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Annotated, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator


# ─── Shared config ────────────────────────────────────────────────────────────

class _Base(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        populate_by_name=True,
        str_strip_whitespace=True,
    )


# ═══════════════════════════════════════════════════════════════════════════════
# ENUMS
# ═══════════════════════════════════════════════════════════════════════════════

class ResultFormat(str, Enum):
    """Supported download formats for the result endpoint."""
    XLSX = "xlsx"
    CSV  = "csv"


class ResultSortField(str, Enum):
    """Column to sort the exported rows by."""
    RANK       = "rank"
    NAME       = "name"
    ROLL       = "roll"
    MARKS      = "marks"
    PERCENTAGE = "percentage"
    GRADE      = "grade"
    DATE       = "date"


# ═══════════════════════════════════════════════════════════════════════════════
# PER-STUDENT ROW
# ═══════════════════════════════════════════════════════════════════════════════

class StudentResultRow(_Base):
    """
    One student's result record — a single row in the generated sheet.

    All fields that appear directly as Excel columns are required.
    AI feedback fields are optional and only written when include_feedback=true.

    Example
    -------
    {
        "student_name":    "Aarav Sharma",
        "roll_number":     "R10001",
        "subject":         "Science",
        "total_marks":     42.5,
        "max_marks":       50.0,
        "percentage":      85.0,
        "grade":           "A",
        "evaluation_date": "24 Jun 2026"
    }
    """

    student_name: Annotated[
        str,
        Field(min_length=1, max_length=120, description="Full name of the student.", examples=["Aarav Sharma"]),
    ]

    roll_number: Annotated[
        str,
        Field(min_length=1, max_length=40, description="Unique roll/registration number.", examples=["R10001"]),
    ]

    subject: Annotated[
        str,
        Field(min_length=1, max_length=80, description="Subject or paper name.", examples=["Science"]),
    ]

    total_marks: Annotated[
        float,
        Field(ge=0.0, description="Marks awarded to the student.", examples=[42.5]),
    ]

    max_marks: Annotated[
        float,
        Field(ge=1.0, description="Maximum marks for the paper.", examples=[50.0]),
    ]

    percentage: Annotated[
        float,
        Field(ge=0.0, le=100.0, description="Score as a percentage (0 – 100).", examples=[85.0]),
    ]

    grade: Annotated[
        str,
        Field(
            min_length=1,
            max_length=5,
            description="Letter grade (A+, A, B+, B, C, D, F).",
            examples=["A"],
        ),
    ]

    evaluation_date: Annotated[
        str,
        Field(
            default_factory=lambda: datetime.now(timezone.utc).strftime("%d %b %Y"),
            description="Date the evaluation was run (human-readable).",
            examples=["24 Jun 2026"],
        ),
    ]

    # ── Optional fields ───────────────────────────────────────────────────────

    class_name: Annotated[
        Optional[str],
        Field(default=None, max_length=60, description="Class or section (e.g. 'Class 10 A').", examples=["Class 10 A"]),
    ]

    feedback: Annotated[
        Optional[str],
        Field(default=None, max_length=500, description="One-line AI feedback comment for the student."),
    ]

    rank: Annotated[
        Optional[int],
        Field(default=None, ge=1, description="Class rank (1-indexed, ascending marks order)."),
    ]

    # ── Computed property ─────────────────────────────────────────────────────

    @property
    def pass_fail(self) -> str:
        """Derived from percentage — recalculated at render time using pass_mark."""
        return ""  # Calculated in ExcelService using the request-level pass_mark.

    @field_validator("percentage", mode="before")
    @classmethod
    def _round_pct(cls, v: object) -> float:
        """Ensure percentage is always rounded to 2 d.p."""
        try:
            return round(float(v), 2)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            return 0.0


# ═══════════════════════════════════════════════════════════════════════════════
# BULK EXPORT REQUEST  (POST /results/export/bulk)
# ═══════════════════════════════════════════════════════════════════════════════

class BulkResultRequest(_Base):
    """
    Request body for POST /api/v1/results/export/bulk.

    Accepts a list of student results (e.g. collected from the evaluation engine)
    and generates a downloadable Excel or CSV file immediately — no database
    lookup required.

    Example
    -------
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
                "student_name": "Aarav Sharma",
                "roll_number":  "R10001",
                "subject":      "Science",
                "total_marks":  42.5,
                "max_marks":    50.0,
                "percentage":   85.0,
                "grade":        "A",
                "evaluation_date": "24 Jun 2026",
                "feedback":     "Excellent — strong conceptual understanding."
            }
        ]
    }
    """

    exam_name: Annotated[
        str,
        Field(min_length=1, max_length=120, description="Name of the exam or test.", examples=["Unit Test 1"]),
    ]

    class_name: Annotated[
        str,
        Field(min_length=1, max_length=80, description="Class or batch identifier.", examples=["Class 10 A"]),
    ]

    subject: Annotated[
        str,
        Field(min_length=1, max_length=80, description="Subject name.", examples=["Science"]),
    ]

    max_marks: Annotated[
        float,
        Field(ge=1.0, le=500.0, description="Maximum marks for the paper.", examples=[50.0]),
    ]

    pass_mark: Annotated[
        float,
        Field(
            default=33.0,
            ge=1.0,
            le=100.0,
            description="Minimum percentage to be considered a Pass (default 33 %).",
            examples=[33.0],
        ),
    ]

    format: Annotated[
        ResultFormat,
        Field(
            default=ResultFormat.XLSX,
            description="Output format: 'xlsx' (default) or 'csv'.",
            examples=["xlsx"],
        ),
    ]

    include_feedback: Annotated[
        bool,
        Field(
            default=True,
            description="When true, a 'Feedback' column is added to the sheet.",
        ),
    ]

    results: Annotated[
        list[StudentResultRow],
        Field(
            min_length=1,
            description="List of student result rows.  At least one entry is required.",
        ),
    ]

    exam_date: Annotated[
        Optional[str],
        Field(
            default=None,
            description="Exam date (human-readable).  Appears in the sheet header.",
            examples=["24 Jun 2026"],
        ),
    ]


# ═══════════════════════════════════════════════════════════════════════════════
# GET EXPORT QUERY PARAMS  (GET /results/export)
# ═══════════════════════════════════════════════════════════════════════════════

class ResultExportParams(_Base):
    """
    Query parameters for GET /api/v1/results/export.
    Injected via FastAPI Depends().

    When exam_id is provided, results are fetched from the database.
    When omitted, sample/stub data is returned (useful for UI testing).
    """

    exam_name: Annotated[
        str,
        Field(default="Sample Exam", description="Exam name label in the sheet header."),
    ]

    class_name: Annotated[
        str,
        Field(default="Class 10 A", description="Class or batch name."),
    ]

    subject: Annotated[
        str,
        Field(default="Science", description="Subject name."),
    ]

    format: Annotated[
        ResultFormat,
        Field(default=ResultFormat.XLSX, description="Export format: xlsx or csv."),
    ]

    pass_mark: Annotated[
        float,
        Field(default=33.0, ge=1.0, le=100.0, description="Pass threshold (%)"),
    ]

    include_feedback: Annotated[
        bool,
        Field(default=True, description="Include the AI feedback column."),
    ]

    sort_by: Annotated[
        ResultSortField,
        Field(default=ResultSortField.RANK, description="Column to sort rows by."),
    ]

    sort_desc: Annotated[
        bool,
        Field(default=False, description="Set true for descending order."),
    ]
