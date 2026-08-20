"""
schemas/teacher.py

Pydantic v2 request / response schemas for the TopperGrade Teacher module.

These schemas are designed for the /api/v1/teacher/* namespace.
They intentionally reuse types from schemas/dashboard.py where natural
(ExamCreate, ExamUpdate, ExamResponse, AnswerKeyUploadResponse, etc.) so
the two teacher-facing routers (/dashboard and /teacher) stay consistent.

Schema groups
-------------
1. Profile        — TeacherProfile, TeacherProfileUpdate, TeacherProfileResponse
2. Stats          — TeacherStats, SubjectStats, ClassStats
3. Exam           — TeacherExamItem, TeacherExamListResponse
4. Upload         — UploadSheetsResponse, BulkSheetUploadResponse
5. Evaluation     — StartEvaluationRequest, StartEvaluationResponse, EvalSheetItem
6. Results        — TeacherResultRow, TeacherResultsResponse
7. Export         — ExportAllRequest
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from enum import Enum
from typing import Annotated, Optional

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator


# ─── Shared base config ────────────────────────────────────────────────────────

class _Base(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        populate_by_name=True,
        str_strip_whitespace=True,
    )


# ═══════════════════════════════════════════════════════════════════════════════
# 1.  PROFILE
# ═══════════════════════════════════════════════════════════════════════════════

class TeacherProfile(_Base):
    """
    Public teacher profile returned by GET /api/v1/teacher/profile.

    Populated from the User ORM row + aggregate AnswerSheet counts.
    """

    id:          uuid.UUID
    name:        str
    email:       str
    is_verified: bool
    joined_at:   datetime

    # Extended fields (stored externally or derived)
    subjects: Annotated[
        list[str],
        Field(default_factory=list, description="List of subjects this teacher teaches."),
    ]
    classes: Annotated[
        list[str],
        Field(default_factory=list, description="List of classes / sections (e.g. 'Class 10 A')."),
    ]
    profile_picture_url: Optional[str] = None

    # Aggregate stats embedded in profile
    total_exams:         int = 0
    total_uploads:       int = 0
    total_evaluations:   int = 0
    pending_evaluations: int = 0


class TeacherProfileUpdate(_Base):
    """Payload for PATCH /teacher/profile. All fields optional."""

    name: Annotated[Optional[str], Field(default=None, min_length=2, max_length=100)]
    email: Annotated[Optional[EmailStr], Field(default=None)]
    subjects: Annotated[Optional[list[str]], Field(default=None, description="Replace full subjects list.")]
    classes:  Annotated[Optional[list[str]], Field(default=None, description="Replace full classes list.")]

    current_password: Annotated[Optional[str], Field(default=None, min_length=1)]
    new_password: Annotated[Optional[str], Field(default=None, min_length=8, max_length=128)]

    @field_validator("name", mode="before")
    @classmethod
    def normalise_name(cls, v):
        if isinstance(v, str):
            return " ".join(v.split())
        return v


class TeacherProfileResponse(_Base):
    """Returned after a successful PATCH /teacher/profile."""

    message: str = "Profile updated successfully."
    profile: TeacherProfile


# ═══════════════════════════════════════════════════════════════════════════════
# 2.  STATS
# ═══════════════════════════════════════════════════════════════════════════════

class SubjectStats(_Base):
    """Per-subject aggregate statistics across all exams by this teacher."""

    subject:           str
    total_sheets:      int
    completed_sheets:  int
    average_marks:     float
    average_pct:       float
    pass_percentage:   float
    top_grade:         str


class ClassStats(_Base):
    """Per-class aggregate statistics across all exams by this teacher."""

    class_name:        str
    total_students:    int
    total_exams:       int
    average_marks:     float
    average_pct:       float
    best_student_name: Optional[str] = None


class GradeDistributionEntry(_Base):
    """One grade bucket for the dashboard pie / bar charts."""

    grade:      str
    count:      int
    percentage: float = 0.0


class TopicWeakItem(_Base):
    topic:      str
    subject:    str = "Unknown"
    chapter:    str = "General"
    weak_count: int = 0


class TopicStrongItem(_Base):
    topic:         str
    subject:       str = "Unknown"
    accuracy_pct:  float = 0.0


class TopicTrendItem(_Base):
    topic:     str
    delta_pct: float = 0.0


class StudentTopicBreakdown(_Base):
    student_key:  str
    student_name: str
    roll_number:  Optional[str] = None
    topics:       list[TopicWeakItem] = Field(default_factory=list)


class TopicAnalyticsSummary(_Base):
    most_incorrect_topic:       Optional[str] = None
    most_incorrect_count:       int = 0
    most_improved_topic:        Optional[str] = None
    most_improved_delta:        float = 0.0
    average_topic_accuracy_pct: float = 0.0
    weak_topics:                list[TopicWeakItem] = Field(default_factory=list)
    strong_topics:              list[TopicStrongItem] = Field(default_factory=list)
    improvement_trend:          list[TopicTrendItem] = Field(default_factory=list)
    students:                   list[StudentTopicBreakdown] = Field(default_factory=list)


class TeacherStats(_Base):
    """
    Teacher-level KPIs returned by GET /teacher/dashboard.

    All counts are derived from the ManualEvaluation table (source of truth)
    plus the AnswerSheet table for upload counts.
    """

    total_students:        Annotated[int,   Field(ge=0, description="Unique students with a saved evaluation.")]
    total_exams:           Annotated[int,   Field(ge=0, description="Unique exam names across saved evaluations.")]
    total_uploads:         Annotated[int,   Field(ge=0, description="Total answer sheets uploaded by this teacher.")]
    pending_evaluations:   Annotated[int,   Field(ge=0, description="Uploaded sheets that have no saved evaluation yet.")]
    completed_evaluations: Annotated[int,   Field(ge=0, description="Sheets with a saved ManualEvaluation.")]
    failed_evaluations:    Annotated[int,   Field(ge=0, description="Sheets where any pipeline stage failed.")]
    average_class_marks:   Annotated[float, Field(ge=0.0, description="Average marks % across all saved evaluations.")]
    pass_rate_pct:         Annotated[float, Field(ge=0.0, le=100.0, description="Pass rate across saved evaluations.")]

    grade_distribution: list[GradeDistributionEntry] = Field(default_factory=list)
    subject_stats:      list[SubjectStats]            = Field(default_factory=list)
    class_stats:        list[ClassStats]              = Field(default_factory=list)
    topic_analytics:    TopicAnalyticsSummary         = Field(default_factory=TopicAnalyticsSummary)
    computed_at:        datetime


# ═══════════════════════════════════════════════════════════════════════════════
# 3.  EXAM
# ═══════════════════════════════════════════════════════════════════════════════

class TeacherExamItem(_Base):
    """
    One row in the teacher's exam list.

    Note: This schema represents a conceptual exam group — until the Exam ORM
    model is added, exams are derived from AnswerSheet metadata patterns.
    TODO: replace with real Exam ORM join.
    """

    id:            uuid.UUID
    exam_name:     str
    subject:       str
    class_name:    str
    maximum_marks: float
    exam_date:     Optional[date] = None

    total_sheets:      int = 0
    completed_sheets:  int = 0
    pending_sheets:    int = 0
    failed_sheets:     int = 0
    has_answer_key:    bool = False

    status:     str     # "draft" | "active" | "processing" | "completed" | "archived"
    created_at: datetime


class TeacherExamListResponse(_Base):
    """Paginated list of teacher exams returned by GET /teacher/exams."""

    total:     int
    page:      int
    page_size: int
    pages:     int
    exams:     list[TeacherExamItem]


# ═══════════════════════════════════════════════════════════════════════════════
# 4.  UPLOAD
# ═══════════════════════════════════════════════════════════════════════════════

class SheetUploadItem(_Base):
    """One successfully uploaded answer sheet within a multi-sheet upload."""

    id:                str
    original_filename: str
    stored_filename:   str
    file_size_kb:      float
    status:            str = "uploaded"


class SheetUploadError(_Base):
    """One failed file within a multi-sheet upload."""

    filename: str
    reason:   str


class BulkSheetUploadResponse(_Base):
    """
    Response for POST /teacher/upload-answer-sheets (multi-file or bulk ZIP).
    """

    total_received:  int
    success_count:   int
    failed_count:    int
    uploaded:        list[SheetUploadItem]
    errors:          list[SheetUploadError]
    message:         str = "Upload complete. OCR and grading will start automatically."


# ═══════════════════════════════════════════════════════════════════════════════
# 5.  EVALUATION
# ═══════════════════════════════════════════════════════════════════════════════

class EvalMode(str, Enum):
    """Which answer sheets to include in the evaluation run."""
    ALL_PENDING   = "all_pending"    # Every sheet not yet graded
    ALL_SHEETS    = "all_sheets"     # Re-evaluate every sheet (re-grade)
    SPECIFIC      = "specific"       # Evaluate only the listed sheet IDs


class StartEvaluationRequest(_Base):
    """
    Payload for POST /teacher/start-evaluation.

    Examples
    --------
    Evaluate all pending sheets uploaded by this teacher:
        { "mode": "all_pending" }

    Re-evaluate specific sheets:
        { "mode": "specific", "sheet_ids": ["<uuid1>", "<uuid2>"] }
    """

    mode: Annotated[
        EvalMode,
        Field(default=EvalMode.ALL_PENDING, description="Which sheets to evaluate."),
    ]

    sheet_ids: Annotated[
        Optional[list[uuid.UUID]],
        Field(
            default=None,
            description="Required when mode='specific'. List of AnswerSheet UUIDs to evaluate.",
        ),
    ]

    subject: Annotated[
        Optional[str],
        Field(default=None, description="Limit evaluation to sheets of this subject."),
    ]
    class_name: Annotated[
        Optional[str],
        Field(default=None, description="Limit evaluation to sheets of this class."),
    ]


class EvalSheetItem(_Base):
    """Status of a single sheet within an evaluation run."""

    sheet_id:          uuid.UUID
    original_filename: str
    previous_status:   str
    new_status:        str


class StartEvaluationResponse(_Base):
    """
    Returned by POST /teacher/start-evaluation.
    Evaluation runs asynchronously in the background.
    """

    queued:     int
    skipped:    int
    sheets:     list[EvalSheetItem]
    message:    str = "Evaluation started. Results will be available once grading completes."
    started_at: datetime


# ═══════════════════════════════════════════════════════════════════════════════
# 6.  RESULTS
# ═══════════════════════════════════════════════════════════════════════════════

class TeacherResultRow(_Base):
    """
    One student's graded result in the teacher's results table.
    """

    sheet_id:          str
    student_name:      Optional[str] = None
    roll_number:       Optional[str] = None
    original_filename: str

    # Populated from ManualEvaluation when one has been saved
    exam_name:    Optional[str] = None
    # Human-friendly label: student name (+ exam) when eval exists, else filename
    display_name: Optional[str] = None

    subject:    str
    class_name: str

    marks:      float
    max_marks:  float
    percentage: float
    grade:      str

    grading_status: str
    uploaded_at:    datetime
    graded_at:      Optional[datetime] = None

    # AI / teacher feedback summary
    teacher_comment: Optional[str] = None


class TeacherResultsResponse(_Base):
    """
    Paginated results table returned by GET /teacher/results.
    Includes class-level aggregate stats.
    """

    total:          int
    page:           int
    page_size:      int
    pages:          int
    results:        list[TeacherResultRow]

    # Class aggregate
    class_average:  float = 0.0
    highest_marks:  float = 0.0
    lowest_marks:   float = 0.0
    pass_count:     int   = 0
    fail_count:     int   = 0
    pass_percentage: float = 0.0


class SheetEvaluationDetail(_Base):
    """Detail payload for the evaluation / PDF viewer page."""

    id:                str
    original_filename: str
    display_name:      Optional[str] = None
    file_type:         str
    is_pdf:            bool

    subject:           str
    class_name:        str
    student_name:      Optional[str] = None
    roll_number:       Optional[str] = None
    section:           Optional[str] = None
    student_email:     Optional[str] = None
    extracted_student_info: Optional[dict] = None

    upload_status:     str
    ocr_status:        str
    grading_status:    str

    marks:             Optional[float] = None
    max_marks:         Optional[float] = None
    percentage:        Optional[float] = None
    grade:             Optional[str] = None

    uploaded_at:       datetime
    graded_at:         Optional[datetime] = None
    teacher_comment:   Optional[str] = None

    file_url:          str
    static_url:        str


# ═══════════════════════════════════════════════════════════════════════════════
# 7.  EXPORT
# ═══════════════════════════════════════════════════════════════════════════════

class ExportAllRequest(_Base):
    """
    Optional filters for GET /teacher/export-excel and GET /teacher/export-pdf.
    Passed as query parameters (flat fields, not JSON body for GET requests).
    """

    subject:       Optional[str]  = None
    class_name:    Optional[str]  = None
    from_date:     Optional[date] = None
    to_date:       Optional[date] = None
    include_feedback: bool        = True
    pass_mark:     float          = Field(default=33.0, ge=1.0, le=100.0)
