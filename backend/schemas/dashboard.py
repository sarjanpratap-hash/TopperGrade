"""
backend/schemas/dashboard.py

Pydantic v2 request and response schemas for the Teacher Dashboard module.

Schemas are organised in five groups:
  1. Enums       – ExamStatus, ProcessingStatus, ExportFormat
  2. Exam CRUD   – ExamCreate, ExamUpdate, ExamResponse
  3. Upload      – AnswerKeyUploadResponse, AnswerSheetUploadResponse, BulkUploadResponse
  4. Monitoring  – ProcessingStatusItem, ProcessingStatusSummary
  5. Results     – StudentResult, ResultsTableResponse
  6. Analytics   – GradeDistribution, DashboardAnalytics
  7. Export      – ExportRequest
"""

import uuid
from datetime import date, datetime
from enum import Enum
from typing import Annotated, Any, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator


# ═══════════════════════════════════════════════════════════════════════════════
# ENUMS
# ═══════════════════════════════════════════════════════════════════════════════


class ExamStatus(str, Enum):
    """
    Lifecycle states of an exam from creation through result publication.

    DRAFT       — created but answer key not yet uploaded.
    ACTIVE      — answer key uploaded; accepting student answer-sheet uploads.
    PROCESSING  — at least one answer sheet is still being OCR'd or graded.
    COMPLETED   — all answer sheets graded; results available.
    ARCHIVED    — exam locked; read-only access for historical records.
    """

    DRAFT      = "draft"
    ACTIVE     = "active"
    PROCESSING = "processing"
    COMPLETED  = "completed"
    ARCHIVED   = "archived"


class ProcessingStatus(str, Enum):
    """
    Per-sheet pipeline status covering upload → OCR → AI grading.

    UPLOADED        — file received and stored; awaiting OCR worker.
    OCR_RUNNING     — OCR worker is actively extracting text.
    GRADING_RUNNING — AI grading is running on the extracted text.
    COMPLETED       — both OCR and grading finished successfully.
    FAILED          — one or more pipeline stages failed.
    """

    UPLOADED        = "uploaded"
    OCR_RUNNING     = "ocr_running"
    GRADING_RUNNING = "grading_running"
    COMPLETED       = "completed"
    FAILED          = "failed"


class ExportFormat(str, Enum):
    """Supported result-export file formats."""

    EXCEL = "excel"
    CSV   = "csv"
    PDF   = "pdf"


# ─── Shared base config ────────────────────────────────────────────────────────


class _BaseSchema(BaseModel):
    """
    Pydantic v2 configuration shared by every schema in this module.

    - from_attributes     : construct from SQLAlchemy ORM instances directly.
    - populate_by_name    : accept both field name and alias in input.
    - str_strip_whitespace: auto-strip leading/trailing whitespace.
    """

    model_config = ConfigDict(
        from_attributes=True,
        populate_by_name=True,
        str_strip_whitespace=True,
    )


# ═══════════════════════════════════════════════════════════════════════════════
# EXAM CRUD
# ═══════════════════════════════════════════════════════════════════════════════


class ExamCreate(_BaseSchema):
    """
    Payload for POST /api/v1/dashboard/exams.

    Example JSON
    ------------
    {
        "exam_name":     "Mathematics Unit Test 1",
        "subject":       "Mathematics",
        "class_name":    "Class 10 A",
        "maximum_marks": 100,
        "exam_date":     "2024-09-15"
    }
    """

    exam_name: Annotated[
        str,
        Field(
            min_length=2,
            max_length=200,
            description="Descriptive name of the exam (e.g. 'Unit Test 1 — Mathematics').",
            examples=["Mathematics Unit Test 1"],
        ),
    ]

    subject: Annotated[
        str,
        Field(
            min_length=1,
            max_length=100,
            description="Subject or paper name (e.g. 'Mathematics', 'General Science').",
            examples=["Mathematics"],
        ),
    ]

    class_name: Annotated[
        str,
        Field(
            min_length=1,
            max_length=50,
            description="Class / section identifier (e.g. 'Class 10 A', 'Grade 12 Science').",
            examples=["Class 10 A"],
        ),
    ]

    maximum_marks: Annotated[
        float,
        Field(
            ge=1,
            le=1000,
            description="Total maximum marks for the exam.  Supports fractional values.",
            examples=[100.0],
        ),
    ]

    exam_date: Annotated[
        date,
        Field(
            description="Date on which the exam was or will be conducted (YYYY-MM-DD).",
            examples=["2024-09-15"],
        ),
    ]

    description: Annotated[
        Optional[str],
        Field(
            default=None,
            max_length=1_000,
            description="Optional notes about the exam (syllabus covered, instructions, etc.).",
        ),
    ]

    # ── Validators ────────────────────────────────────────────────────────────

    @field_validator("exam_name", "subject", "class_name", mode="before")
    @classmethod
    def normalise_text(cls, v: Any) -> str:
        """Collapse internal whitespace to single spaces."""
        if isinstance(v, str):
            return " ".join(v.split())
        return v


class ExamUpdate(_BaseSchema):
    """
    Payload for PATCH /api/v1/dashboard/exams/{exam_id}.
    All fields are optional — only provided fields are updated.
    """

    exam_name:     Optional[str]   = Field(default=None, min_length=2, max_length=200)
    subject:       Optional[str]   = Field(default=None, min_length=1, max_length=100)
    class_name:    Optional[str]   = Field(default=None, min_length=1, max_length=50)
    maximum_marks: Optional[float] = Field(default=None, ge=1, le=1_000)
    exam_date:     Optional[date]  = None
    description:   Optional[str]   = Field(default=None, max_length=1_000)


class ExamResponse(_BaseSchema):
    """
    Public representation of an exam record returned by the API.

    Counters (total_students, processed_count, completed_count, failed_count)
    are computed at query time and are not stored as columns.
    """

    id: Annotated[uuid.UUID, Field(description="Unique exam identifier.")]

    exam_name:     str
    subject:       str
    class_name:    str
    maximum_marks: float
    exam_date:     date
    description:   Optional[str] = None

    status: Annotated[
        ExamStatus,
        Field(description="Current lifecycle state of the exam."),
    ]

    has_answer_key: Annotated[
        bool,
        Field(description="True when an official answer key has been uploaded."),
    ]

    total_students: Annotated[
        int,
        Field(ge=0, description="Total answer sheets uploaded for this exam."),
    ]

    processed_count: Annotated[
        int,
        Field(ge=0, description="Answer sheets that have completed the full pipeline."),
    ]

    failed_count: Annotated[
        int,
        Field(ge=0, description="Answer sheets where any pipeline stage failed."),
    ]

    created_by_id: Annotated[
        Optional[uuid.UUID],
        Field(description="UUID of the teacher who created this exam."),
    ]

    created_at: datetime
    updated_at: datetime


# ═══════════════════════════════════════════════════════════════════════════════
# UPLOAD SCHEMAS
# ═══════════════════════════════════════════════════════════════════════════════


class AnswerKeyUploadResponse(_BaseSchema):
    """
    Returned after a successful answer key upload
    (POST /api/v1/dashboard/exams/{exam_id}/answer-key).
    """

    file_id:   uuid.UUID
    exam_id:   uuid.UUID
    filename:  str
    file_type: str
    file_size: int
    status:    str = "uploaded"

    message: Annotated[
        str,
        Field(
            default="Answer key uploaded successfully. Exam is now active.",
            description="Human-readable confirmation message.",
        ),
    ]


class AnswerSheetUploadResponse(_BaseSchema):
    """
    Returned for each individual student answer sheet upload
    (POST /api/v1/dashboard/exams/{exam_id}/answer-sheets).
    """

    id:              uuid.UUID
    exam_id:         uuid.UUID
    original_filename: str
    stored_filename: str
    file_size:       int
    status:          ProcessingStatus = ProcessingStatus.UPLOADED

    message: str = "Answer sheet uploaded successfully. Processing will begin shortly."


class BulkUploadSummary(_BaseSchema):
    """Summary returned after a bulk upload of multiple answer sheets."""

    exam_id:       uuid.UUID
    total_files:   int
    success_count: int
    failed_count:  int
    uploaded:      Annotated[
        list[AnswerSheetUploadResponse],
        Field(description="Details of successfully uploaded sheets."),
    ]
    errors: Annotated[
        list[dict[str, str]],
        Field(
            description=(
                "List of upload failures.  "
                "Each entry has 'filename' and 'reason' keys."
            ),
        ),
    ]


# ═══════════════════════════════════════════════════════════════════════════════
# PROCESSING STATUS MONITORING
# ═══════════════════════════════════════════════════════════════════════════════


class ProcessingStatusItem(_BaseSchema):
    """
    Per-sheet processing status row shown in the teacher's monitoring table.
    """

    id:               uuid.UUID
    original_filename: str
    student_name:     Optional[str] = None
    roll_number:      Optional[str] = None

    upload_status:   ProcessingStatus
    ocr_status:      ProcessingStatus
    grading_status:  ProcessingStatus

    # Derived overall status — the most advanced pipeline state
    overall_status: Annotated[
        ProcessingStatus,
        Field(
            description=(
                "Single status representing the furthest pipeline stage reached.  "
                "FAILED overrides any stage."
            ),
        ),
    ]

    uploaded_at: datetime
    updated_at:  datetime


class ProcessingStatusSummary(_BaseSchema):
    """
    Aggregate processing progress for an entire exam — used to render
    the progress bar and stage counters on the dashboard.
    """

    exam_id:         uuid.UUID
    exam_name:       str
    total:           int
    uploaded:        int   # awaiting OCR
    ocr_running:     int
    grading_running: int
    completed:       int
    failed:          int

    completion_percentage: Annotated[
        float,
        Field(
            ge=0.0,
            le=100.0,
            description="Percentage of sheets that reached COMPLETED status.",
        ),
    ]

    items: Annotated[
        list[ProcessingStatusItem],
        Field(description="Row-level status for each uploaded answer sheet."),
    ]


# ═══════════════════════════════════════════════════════════════════════════════
# RESULTS TABLE
# ═══════════════════════════════════════════════════════════════════════════════


class StudentResult(_BaseSchema):
    """
    A single row in the results table — one row per graded student answer sheet.
    """

    id:           uuid.UUID
    student_name: Annotated[str, Field(description="Student's full name (extracted by OCR or manually entered).")]
    roll_number:  Annotated[str, Field(description="Student's roll / registration number.")]

    marks:       float
    max_marks:   float
    percentage:  Annotated[float, Field(ge=0.0, le=100.0)]
    grade:       str   # A+, A, B+, B, C, D, F

    status: Annotated[
        ProcessingStatus,
        Field(description="Current pipeline status for this student's sheet."),
    ]

    feedback_summary: Annotated[
        Optional[str],
        Field(
            default=None,
            description="One-line teacher comment generated by the grading engine.",
        ),
    ]

    graded_at: Optional[datetime] = None


class ResultsTableResponse(_BaseSchema):
    """
    Paginated results table for a completed exam.
    """

    exam_id:   uuid.UUID
    exam_name: str
    subject:   str

    total:     int
    page:      Annotated[int, Field(ge=1)]
    page_size: Annotated[int, Field(ge=1, le=100)]
    pages:     int

    results: list[StudentResult]


# ═══════════════════════════════════════════════════════════════════════════════
# DASHBOARD ANALYTICS
# ═══════════════════════════════════════════════════════════════════════════════


class GradeDistribution(_BaseSchema):
    """
    Count and percentage of students who received a particular grade.
    Used to render the grade distribution bar / pie chart.
    """

    grade:      str
    count:      int
    percentage: Annotated[float, Field(ge=0.0, le=100.0)]


class DashboardAnalytics(_BaseSchema):
    """
    Aggregate statistics for a single exam — displayed as summary cards
    and charts at the top of the teacher dashboard.

    Example JSON
    ------------
    {
        "exam_id":            "...",
        "exam_name":          "Mathematics Unit Test 1",
        "total_students":     45,
        "average_marks":      68.4,
        "highest_marks":      98.0,
        "lowest_marks":       22.0,
        "average_percentage": 68.4,
        "pass_percentage":    82.2,
        "pass_mark":          40.0,
        "grade_distribution": [
            {"grade": "A+", "count": 5,  "percentage": 11.1},
            {"grade": "A",  "count": 10, "percentage": 22.2},
            ...
        ]
    }
    """

    exam_id:   uuid.UUID
    exam_name: str
    subject:   str

    total_students:     int
    graded_students:    int

    average_marks:      float
    highest_marks:      float
    lowest_marks:       float
    average_percentage: Annotated[float, Field(ge=0.0, le=100.0)]

    pass_percentage: Annotated[
        float,
        Field(
            ge=0.0,
            le=100.0,
            description="Percentage of graded students who scored ≥ pass_mark.",
        ),
    ]

    pass_mark: Annotated[
        float,
        Field(description="The minimum marks required to pass (configurable; default 40 %)."),
    ]

    grade_distribution: list[GradeDistribution]


# ═══════════════════════════════════════════════════════════════════════════════
# EXPORT
# ═══════════════════════════════════════════════════════════════════════════════


class ExportRequest(_BaseSchema):
    """
    Payload for POST /api/v1/dashboard/exams/{exam_id}/export.

    Example JSON
    ------------
    {
        "format": "excel",
        "include_feedback": true,
        "include_component_scores": false
    }
    """

    format: Annotated[
        ExportFormat,
        Field(
            description="Export file format: excel | csv | pdf.",
            examples=["excel"],
        ),
    ]

    include_feedback: Annotated[
        bool,
        Field(
            default=True,
            description="Include AI-generated strengths/weaknesses/suggestions in the export.",
        ),
    ]

    include_component_scores: Annotated[
        bool,
        Field(
            default=False,
            description=(
                "Include per-dimension scores (semantic, keyword, grammar, relevance) "
                "as additional columns in the export."
            ),
        ),
    ]
