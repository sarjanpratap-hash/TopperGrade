"""
backend/schemas/export.py

Pydantic v2 request and response schemas for the
Excel Export and Analytics module.

Schemas are organised in four groups:
  1. Enums       – ExportFormat, SortField, SortOrder
  2. Export      – ExportQueryParams, ExportMetadata
  3. Analytics   – GradeDistribution, QuestionPerformance,
                   PercentilePoint, ExamAnalytics
  4. Rows        – ExportRow  (internal, used by ExportService)
"""

import uuid
from datetime import date, datetime
from enum import Enum
from typing import Annotated, Optional

from pydantic import BaseModel, ConfigDict, Field


# ─── Shared base ──────────────────────────────────────────────────────────────


class _BaseSchema(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        populate_by_name=True,
        str_strip_whitespace=True,
    )


# ═══════════════════════════════════════════════════════════════════════════════
# ENUMS
# ═══════════════════════════════════════════════════════════════════════════════


class ExportFormat(str, Enum):
    """Supported download formats."""

    EXCEL = "excel"
    CSV   = "csv"


class SortField(str, Enum):
    """Column used to sort the export rows."""

    RANK       = "rank"
    NAME       = "student_name"
    ROLL       = "roll_number"
    MARKS      = "marks"
    PERCENTAGE = "percentage"
    GRADE      = "grade"


class SortOrder(str, Enum):
    ASC  = "asc"
    DESC = "desc"


# ═══════════════════════════════════════════════════════════════════════════════
# EXPORT
# ═══════════════════════════════════════════════════════════════════════════════


class ExportQueryParams(_BaseSchema):
    """
    Query-parameter schema for both export endpoints.
    Injected via FastAPI Depends() to keep route signatures clean.
    """

    sort_by:    SortField  = Field(default=SortField.RANK,  description="Column to sort rows by.")
    sort_order: SortOrder  = Field(default=SortOrder.ASC,   description="Ascending or descending.")
    include_feedback: bool = Field(
        default=True,
        description="Include AI feedback columns (strengths, weaknesses, suggestions).",
    )
    pass_mark: Annotated[
        float,
        Field(
            default=33.0,
            ge=1.0,
            le=100.0,
            description="Minimum percentage to be marked as Pass (default 33 %).",
        ),
    ]


class ExportMetadata(_BaseSchema):
    """
    Returned in the `Content-Disposition` / response headers and in
    the INFO sheet of the Excel workbook.
    """

    exam_id:        uuid.UUID
    exam_name:      str
    subject:        Optional[str]
    class_name:     Optional[str]
    exam_date:      Optional[date]
    total_rows:     int
    format:         ExportFormat
    generated_at:   datetime
    generated_by:   str   # teacher name


# ─── Internal row model ───────────────────────────────────────────────────────


class ExportRow(_BaseSchema):
    """
    One student record as it appears in the exported file.
    Used internally by ExportService to build the DataFrame.
    """

    rank:           Optional[int]
    student_name:   str
    roll_number:    Optional[str]
    class_name:     Optional[str]
    exam_name:      str
    subject:        Optional[str]
    exam_date:      Optional[str]

    marks:          float
    max_marks:      float
    percentage:     float
    grade:          str
    pass_fail:      str   # "Pass" | "Fail"

    # AI Feedback (optional — omitted when include_feedback=False)
    strengths:      Optional[str] = None   # newline-joined list
    weaknesses:     Optional[str] = None
    suggestions:    Optional[str] = None
    teacher_comment: Optional[str] = None

    status:         str   # completed | failed | …


# ═══════════════════════════════════════════════════════════════════════════════
# ANALYTICS
# ═══════════════════════════════════════════════════════════════════════════════


class GradeDistribution(_BaseSchema):
    """
    Count of students who achieved each grade.
    Keys are the letter grades; values are student counts.

    Example
    -------
    {"A+": 45, "A": 120, "B+": 80, "B": 60, "C": 40, "D": 30, "F": 25}
    """

    A_plus: Annotated[int, Field(alias="A+", default=0, ge=0)]
    A:      Annotated[int, Field(alias="A",  default=0, ge=0)]
    B_plus: Annotated[int, Field(alias="B+", default=0, ge=0)]
    B:      Annotated[int, Field(alias="B",  default=0, ge=0)]
    C:      Annotated[int, Field(alias="C",  default=0, ge=0)]
    D:      Annotated[int, Field(alias="D",  default=0, ge=0)]
    F:      Annotated[int, Field(alias="F",  default=0, ge=0)]

    model_config = ConfigDict(
        from_attributes=True,
        populate_by_name=True,
    )

    def to_dict(self) -> dict[str, int]:
        """Return a plain {grade_label: count} dict for API responses."""
        return {
            "A+": self.A_plus,
            "A":  self.A,
            "B+": self.B_plus,
            "B":  self.B,
            "C":  self.C,
            "D":  self.D,
            "F":  self.F,
        }


class QuestionPerformance(_BaseSchema):
    """
    Per-question aggregate performance across all students.
    Used to build the "question-wise performance" section of analytics.
    """

    question_number:    str
    total_attempted:    int
    average_marks:      float
    average_confidence: float   # 0 – 1, from OCR confidence scores
    high_score:         float
    low_score:          float


class PercentilePoint(_BaseSchema):
    """Single point on the score percentile distribution curve."""

    percentile: Annotated[float, Field(ge=0.0, le=100.0)]
    score:      float


class ExamAnalytics(_BaseSchema):
    """
    Full analytics payload returned by GET /analytics/{exam_id}.

    The `grade_distribution` field is a plain dict (not GradeDistribution)
    for easy JSON serialisation without alias complications in the response.
    """

    exam_id:     uuid.UUID
    exam_name:   str
    subject:     Optional[str]
    class_name:  Optional[str]
    exam_date:   Optional[date]

    # ── Core stats ──────────────────────────────────────────────────────────
    total_students:   Annotated[int,   Field(ge=0, description="Total students with a graded submission.")]
    average_marks:    Annotated[float, Field(description="Mean marks across all graded students.")]
    highest_marks:    Annotated[float, Field(description="Highest individual score.")]
    lowest_marks:     Annotated[float, Field(description="Lowest individual score.")]
    median_marks:     Annotated[float, Field(description="Median score.")]
    std_deviation:    Annotated[float, Field(description="Standard deviation of scores.")]
    pass_percentage:  Annotated[float, Field(ge=0.0, le=100.0, description="% of students who passed.")]
    fail_count:       Annotated[int,   Field(ge=0)]
    pass_count:       Annotated[int,   Field(ge=0)]

    max_marks:        float

    # ── Grade distribution dict — keys are grade strings ──────────────────
    grade_distribution: Annotated[
        dict[str, int],
        Field(
            description="Map of grade label → student count.  e.g. {'A+': 45, 'A': 120, …}",
            examples=[{"A+": 45, "A": 120, "B+": 80, "B": 60, "C": 40, "D": 30, "F": 25}],
        ),
    ]

    # ── Optional extended data ─────────────────────────────────────────────
    question_performance: Annotated[
        Optional[list[QuestionPerformance]],
        Field(
            default=None,
            description="Per-question breakdown.  Populated when OCR data is available.",
        ),
    ]

    percentile_distribution: Annotated[
        Optional[list[PercentilePoint]],
        Field(
            default=None,
            description=(
                "Score-to-percentile mapping sampled at p10, p25, p50, p75, p90, p95, p99. "
                "Null when fewer than 5 students."
            ),
        ),
    ]

    computed_at: datetime
