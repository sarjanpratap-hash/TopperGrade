"""
backend/schemas/student.py

Pydantic v2 request and response schemas for the Student Dashboard module.

Schemas are organised in five groups:
  1. Enums         – ProfileUpdateField
  2. Profile       – StudentProfile, StudentProfileUpdate
  3. Results       – ExamResultSummary, AIFeedback, ExamResultDetail
  4. Dashboard     – StudentDashboardStats, StudentDashboard
  5. History       – ExamHistoryItem, ExamHistoryResponse
  6. Downloads     – ReportDownloadResponse
"""

import uuid
from datetime import date, datetime
from typing import Annotated, Any, Optional

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    field_validator,
    model_validator,
)


# ─── Shared base config ────────────────────────────────────────────────────────


class _BaseSchema(BaseModel):
    """
    Pydantic v2 configuration shared by every schema in this module.

    - from_attributes     : construct from SQLAlchemy ORM instances.
    - populate_by_name    : accept both alias and field name.
    - str_strip_whitespace: auto-strip leading/trailing whitespace.
    """

    model_config = ConfigDict(
        from_attributes=True,
        populate_by_name=True,
        str_strip_whitespace=True,
    )


# ═══════════════════════════════════════════════════════════════════════════════
# PROFILE
# ═══════════════════════════════════════════════════════════════════════════════


class StudentProfile(_BaseSchema):
    """
    Public student profile returned by GET /api/v1/student/profile.

    Sensitive fields (hashed_password, reset tokens) are never included.
    """

    id: Annotated[uuid.UUID, Field(description="Unique student identifier.")]

    name: Annotated[str, Field(description="Full display name.")]

    email: Annotated[str, Field(description="Registered email address.")]

    roll_number: Annotated[
        Optional[str],
        Field(default=None, description="School / college roll or registration number."),
    ]

    class_name: Annotated[
        Optional[str],
        Field(default=None, description="Class or section (e.g. 'Class 10 A')."),
    ]

    profile_picture_url: Annotated[
        Optional[str],
        Field(default=None, description="Absolute URL of the student's avatar image."),
    ]

    is_verified: Annotated[
        bool,
        Field(description="True when the student's email has been verified."),
    ]

    joined_at: Annotated[
        datetime,
        Field(description="UTC timestamp when the account was created."),
    ]


class StudentProfileUpdate(_BaseSchema):
    """
    Payload for PATCH /api/v1/student/profile.

    All fields are optional — only provided fields are updated.
    Changing the password requires the current password for verification.

    Example JSON (name + email only)
    ---------------------------------
    {
        "name":  "Arjun Sharma",
        "email": "arjun.new@school.edu"
    }
    """

    name: Annotated[
        Optional[str],
        Field(
            default=None,
            min_length=2,
            max_length=100,
            description="Updated full display name.",
            examples=["Arjun Sharma"],
        ),
    ]

    email: Annotated[
        Optional[EmailStr],
        Field(
            default=None,
            description="New email address.  Will require re-verification.",
            examples=["arjun.new@school.edu"],
        ),
    ]

    roll_number: Annotated[
        Optional[str],
        Field(
            default=None,
            max_length=50,
            description="Roll number or registration number.",
        ),
    ]

    class_name: Annotated[
        Optional[str],
        Field(
            default=None,
            max_length=50,
            description="Class or section (e.g. 'Class 10 A').",
        ),
    ]

    current_password: Annotated[
        Optional[str],
        Field(
            default=None,
            min_length=1,
            description=(
                "Current password — required when `new_password` is provided.  "
                "Not stored or echoed back."
            ),
        ),
    ]

    new_password: Annotated[
        Optional[str],
        Field(
            default=None,
            min_length=8,
            max_length=128,
            description=(
                "New password (8–128 chars, must include uppercase, lowercase, "
                "digit, and special character).  Requires `current_password`."
            ),
        ),
    ]

    # ── Validators ────────────────────────────────────────────────────────────

    @field_validator("name", mode="before")
    @classmethod
    def normalise_name(cls, v: Any) -> Any:
        if isinstance(v, str):
            return " ".join(v.split())
        return v

    @model_validator(mode="after")
    def password_pair_consistent(self) -> "StudentProfileUpdate":
        """
        If new_password is provided, current_password must also be provided,
        and they must not be identical.
        """
        if self.new_password and not self.current_password:
            raise ValueError(
                "current_password is required when setting a new_password."
            )
        if self.new_password and self.current_password:
            if self.new_password == self.current_password:
                raise ValueError(
                    "new_password must be different from current_password."
                )
        return self


class ProfileUpdateResponse(_BaseSchema):
    """Returned after a successful profile update."""

    message: str = "Profile updated successfully."
    profile: StudentProfile


class ProfilePictureUploadResponse(_BaseSchema):
    """Returned after a successful profile picture upload."""

    message:             str = "Profile picture updated successfully."
    profile_picture_url: str


# ═══════════════════════════════════════════════════════════════════════════════
# RESULTS
# ═══════════════════════════════════════════════════════════════════════════════


class AIFeedback(_BaseSchema):
    """
    AI-generated qualitative feedback for a specific exam submission.

    strengths       — what the student did well.
    weaknesses      — gaps, errors, or missing points.
    suggestions     — actionable improvement tips.
    teacher_comment — concise teacher-level summary sentence.
    """

    strengths: Annotated[
        list[str],
        Field(
            description="Aspects of the answer that were correct or well-expressed.",
            examples=[["Good understanding of the core concept."]],
        ),
    ]

    weaknesses: Annotated[
        list[str],
        Field(
            description="Gaps or errors identified in the student's answers.",
            examples=[["Missing explanation of the process steps."]],
        ),
    ]

    suggestions: Annotated[
        list[str],
        Field(
            description="Specific, actionable steps the student can take to improve.",
            examples=[["Review the diagram in Chapter 4 and practice labelling."]],
        ),
    ]

    teacher_comment: Annotated[
        str,
        Field(
            description="One-sentence teacher-level summary of overall performance.",
            examples=["Good attempt — revise Unit 3 for full marks next time."],
        ),
    ]


class ExamResultSummary(_BaseSchema):
    """
    Compact result row displayed in the student's results list and history.
    """

    id:         uuid.UUID
    exam_id:    uuid.UUID
    exam_name:  str
    subject:    str
    class_name: str

    marks:      float
    max_marks:  float
    percentage: Annotated[float, Field(ge=0.0, le=100.0)]
    grade:      str    # A+, A, B+, B, C, D, F

    exam_date:  date
    graded_at:  Optional[datetime] = None

    status: Annotated[
        str,
        Field(
            description="Pipeline status: uploaded | ocr_running | grading_running | completed | failed.",
        ),
    ]


class ExamResultDetail(_BaseSchema):
    """
    Full result returned by GET /api/v1/student/results/{exam_id}.

    Includes the compact summary plus the AI feedback and component scores
    so the student can understand exactly how marks were awarded.
    """

    summary: ExamResultSummary

    feedback: Annotated[
        Optional[AIFeedback],
        Field(
            default=None,
            description="AI-generated feedback.  None when grading is not yet complete.",
        ),
    ]

    component_scores: Annotated[
        Optional[dict[str, float]],
        Field(
            default=None,
            description=(
                "Per-dimension scores (semantic_similarity, keyword_coverage, "
                "grammar_score, relevance_score) — all normalised to [0, 1]."
            ),
        ),
    ]


# ═══════════════════════════════════════════════════════════════════════════════
# DASHBOARD
# ═══════════════════════════════════════════════════════════════════════════════


class StudentDashboardStats(_BaseSchema):
    """
    Aggregate performance statistics shown on the dashboard overview cards.
    """

    total_exams: Annotated[
        int,
        Field(ge=0, description="Total exams the student has appeared in."),
    ]

    completed_exams: Annotated[
        int,
        Field(ge=0, description="Exams whose grading has been completed."),
    ]

    average_marks: Annotated[
        float,
        Field(description="Average marks across all completed exams."),
    ]

    average_percentage: Annotated[
        float,
        Field(ge=0.0, le=100.0, description="Average percentage across all completed exams."),
    ]

    best_grade: Annotated[
        Optional[str],
        Field(
            default=None,
            description="Highest grade achieved (e.g. 'A+').  None if no exams graded yet.",
        ),
    ]

    best_subject: Annotated[
        Optional[str],
        Field(
            default=None,
            description="Subject in which the student performed best.",
        ),
    ]

    rank_in_class: Annotated[
        Optional[int],
        Field(
            default=None,
            ge=1,
            description="Student's rank in their class based on average marks.",
        ),
    ]

    pending_results: Annotated[
        int,
        Field(ge=0, description="Exams uploaded but not yet fully graded."),
    ]


class StudentDashboard(_BaseSchema):
    """
    Full dashboard payload returned by GET /api/v1/student/dashboard.

    Combines profile, stats, and the 5 most recent exam results so the
    frontend can render the overview page in a single API call.
    """

    profile: StudentProfile
    stats:   StudentDashboardStats

    recent_results: Annotated[
        list[ExamResultSummary],
        Field(
            description="Up to 5 most recently graded exam results.",
        ),
    ]


# ═══════════════════════════════════════════════════════════════════════════════
# EXAM HISTORY
# ═══════════════════════════════════════════════════════════════════════════════


class ExamHistoryResponse(_BaseSchema):
    """
    Paginated list of all exam results for the authenticated student.
    Returned by GET /api/v1/student/results.
    """

    total:     int
    page:      Annotated[int, Field(ge=1)]
    page_size: Annotated[int, Field(ge=1, le=100)]
    pages:     int

    results: list[ExamResultSummary]


# ═══════════════════════════════════════════════════════════════════════════════
# REPORT DOWNLOAD
# ═══════════════════════════════════════════════════════════════════════════════


class ReportDownloadResponse(_BaseSchema):
    """
    Metadata returned by POST /api/v1/student/results/{exam_id}/download
    when the report is generated asynchronously and needs to be polled.

    For synchronous streaming downloads the endpoint returns a FileResponse
    directly; this schema is only used for async / pre-signed URL workflows.
    """

    report_id:    uuid.UUID
    download_url: str
    expires_at:   datetime
    file_size:    Optional[int] = None
    message:      str = "Report generated successfully. Download the file before it expires."


# ═══════════════════════════════════════════════════════════════════════════════
# UPLOADED SHEETS
# ═══════════════════════════════════════════════════════════════════════════════


class UploadedSheetItem(_BaseSchema):
    """One row in the student's uploaded answer-sheets list."""

    id:                str
    original_filename: str
    file_type:         str
    file_size_kb:      float
    upload_status:     str
    ocr_status:        str
    grading_status:    str
    uploaded_at:       datetime


class UploadedSheetsResponse(_BaseSchema):
    """Paginated list of the student's uploaded answer sheets."""

    total:     int
    page:      Annotated[int, Field(ge=1)]
    page_size: Annotated[int, Field(ge=1, le=100)]
    pages:     int
    items:     list[UploadedSheetItem]


# ═══════════════════════════════════════════════════════════════════════════════
# PERFORMANCE CHARTS
# ═══════════════════════════════════════════════════════════════════════════════


class SubjectMarkItem(_BaseSchema):
    """Average marks for a single subject — used in the subject-wise bar chart."""

    subject:          str
    average_marks:    Annotated[float, Field(ge=0.0)]
    average_pct:      Annotated[float, Field(ge=0.0, le=100.0)]
    exams_taken:      Annotated[int,   Field(ge=0)]
    best_grade:       str
    color:            str   # hex color for the chart bar


class PerformanceTrendPoint(_BaseSchema):
    """One data point in the student's performance-over-time line chart."""

    label:       str     # e.g. "Jun 2026" or "Exam 3"
    marks:       float
    percentage:  float
    grade:       str
    exam_name:   str
    exam_date:   str     # ISO date string


class GradeHistoryItem(_BaseSchema):
    """Grade achieved in each exam — used in the grade history bar/timeline chart."""

    exam_name:    str
    subject:      str
    grade:        str
    percentage:   float
    exam_date:    str
    color:        str   # hex color matching the grade


class StudentPerformanceResponse(_BaseSchema):
    """
    Complete performance data returned by GET /api/v1/student/performance.

    Contains three chart datasets:
    - `subject_marks`      — bar chart: average marks per subject
    - `performance_trend`  — line chart: marks over time (last 10 exams)
    - `grade_history`      — timeline: grade per exam
    - `summary`            — aggregated KPIs (best/worst subject, improvement %)
    """

    subject_marks:      list[SubjectMarkItem]
    performance_trend:  list[PerformanceTrendPoint]
    grade_history:      list[GradeHistoryItem]

    # ── Summary stats ──────────────────────────────────────────────────────────
    total_exams:        int
    average_percentage: float
    best_subject:       Optional[str] = None
    weakest_subject:    Optional[str] = None
    improvement_pct:    Optional[float] = None   # % change vs previous exam
    overall_grade:      str = "N/A"

    computed_at:        datetime
