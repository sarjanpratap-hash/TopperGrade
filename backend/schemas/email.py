"""
backend/schemas/email.py

Pydantic v2 request and response schemas for the Email Result System.

Schemas are organised in five groups:
  1. Enums       – EmailStatus, EmailProvider
  2. Request     – SendResultEmailRequest, SendBulkEmailRequest
  3. Sub-models  – StudentResultPayload, AIFeedbackPayload
  4. Response    – EmailDispatchResponse, EmailStatusResponse, BulkEmailResponse
  5. Internal    – EmailTaskPayload (passed to Celery workers)
"""

import uuid
from datetime import datetime
from enum import Enum
from typing import Annotated, Any, Optional

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator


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


class EmailStatus(str, Enum):
    """
    Lifecycle status stored in the email_logs table.

    PENDING   — queued, not yet attempted.
    SENT      — accepted by the provider.
    FAILED    — all retry attempts exhausted.
    RETRYING  — scheduled for another attempt (retries < max_retries).
    """

    PENDING  = "pending"
    SENT     = "sent"
    FAILED   = "failed"
    RETRYING = "retrying"


class EmailProvider(str, Enum):
    """Which transport was used for this delivery attempt."""

    RESEND = "resend"
    SMTP   = "smtp"


# ═══════════════════════════════════════════════════════════════════════════════
# SUB-MODELS
# ═══════════════════════════════════════════════════════════════════════════════


class AIFeedbackPayload(_BaseSchema):
    """
    Stripped-down feedback model for embedding in emails.
    Mirrors backend/schemas/student.py::AIFeedback but kept independent
    so the email module has no cross-schema dependency.
    """

    strengths:       list[str] = Field(default_factory=list)
    weaknesses:      list[str] = Field(default_factory=list)
    suggestions:     list[str] = Field(default_factory=list)
    teacher_comment: str = ""


class StudentResultPayload(_BaseSchema):
    """
    All data needed to render one student's result email and PDF.
    Passed inside both SendResultEmailRequest and each item of the bulk list.
    """

    student_name: Annotated[
        str,
        Field(min_length=1, max_length=150, description="Student's full name."),
    ]

    student_email: Annotated[
        EmailStr,
        Field(description="Delivery address for this student's result."),
    ]

    roll_number: Annotated[
        Optional[str],
        Field(default=None, max_length=50, description="Roll / registration number."),
    ]

    class_name: Annotated[
        Optional[str],
        Field(default=None, max_length=100, description="Class or section."),
    ]

    exam_name: Annotated[
        str,
        Field(min_length=1, max_length=200, description="Exam title."),
    ]

    subject: Annotated[
        Optional[str],
        Field(default=None, max_length=100, description="Subject name."),
    ]

    exam_date: Annotated[
        Optional[str],
        Field(default=None, description="Exam date (any human-readable format, e.g. '10 Jun 2026')."),
    ]

    marks: Annotated[
        float,
        Field(ge=0, description="Marks obtained."),
    ]

    max_marks: Annotated[
        float,
        Field(gt=0, description="Maximum marks for this exam."),
    ]

    percentage: Annotated[
        float,
        Field(ge=0.0, le=100.0, description="Marks as a percentage."),
    ]

    grade: Annotated[
        str,
        Field(max_length=5, description="Grade awarded (e.g. A+, B)."),
    ]

    feedback: Annotated[
        Optional[AIFeedbackPayload],
        Field(default=None, description="AI-generated feedback — omit to skip the feedback section."),
    ]

    teacher_name: Annotated[
        Optional[str],
        Field(default=None, max_length=150, description="Signing teacher's name shown in the email footer."),
    ]

    # ── Derived validator: auto-calculate percentage if 0 ────────────────────
    @field_validator("percentage", mode="before")
    @classmethod
    def ensure_percentage(cls, v: Any, info: Any) -> float:
        if v == 0:
            data = info.data
            if data.get("max_marks") and data.get("marks") is not None:
                return round(data["marks"] / data["max_marks"] * 100, 2)
        return float(v)


# ═══════════════════════════════════════════════════════════════════════════════
# REQUESTS
# ═══════════════════════════════════════════════════════════════════════════════


class SendResultEmailRequest(_BaseSchema):
    """
    Payload for POST /api/v1/email/send-result-email.

    Queues a single result email (and optional PDF attachment).

    Example
    -------
    {
        "student": { "student_name": "Arjun Sharma", "student_email": "arjun@school.edu",
                     "exam_name": "Math Unit Test", "marks": 46, "max_marks": 50,
                     "percentage": 92.0, "grade": "A+" },
        "attach_pdf": true
    }
    """

    student: Annotated[
        StudentResultPayload,
        Field(description="Full result data for the student."),
    ]

    attach_pdf: Annotated[
        bool,
        Field(
            default=True,
            description="When true a PDF result report is generated and attached to the email.",
        ),
    ]

    reply_to: Annotated[
        Optional[EmailStr],
        Field(
            default=None,
            description="Reply-To address (defaults to the sender configured in settings).",
        ),
    ]

    send_at: Annotated[
        Optional[datetime],
        Field(
            default=None,
            description="Schedule the email for a future UTC datetime.  None = send immediately.",
        ),
    ]


class SendBulkEmailRequest(_BaseSchema):
    """
    Payload for POST /api/v1/email/send-bulk-email.

    Queues one email per entry in `students` — each is an independent
    Celery task with its own retry counter.

    Limits
    ------
    - Maximum 500 students per request (to keep API response times acceptable).
    - For larger classes split into multiple requests.
    """

    students: Annotated[
        list[StudentResultPayload],
        Field(
            min_length=1,
            max_length=500,
            description="List of students to email.  Each is queued independently.",
        ),
    ]

    attach_pdf: Annotated[
        bool,
        Field(default=True, description="Attach PDF report for every student."),
    ]

    exam_context: Annotated[
        Optional[str],
        Field(
            default=None,
            max_length=500,
            description="Optional extra context shown in every email (e.g. 'Results declared on 23 Jun 2026').",
        ),
    ]


# ═══════════════════════════════════════════════════════════════════════════════
# RESPONSES
# ═══════════════════════════════════════════════════════════════════════════════


class EmailDispatchResponse(_BaseSchema):
    """
    Returned immediately after a single email is queued.

    `email_log_id` can be polled via GET /api/v1/email/status/{id}.
    """

    email_log_id: uuid.UUID
    status:       EmailStatus
    message:      str = "Email queued successfully."
    queued_at:    datetime


class BulkEmailDispatchItem(_BaseSchema):
    """Per-student dispatch receipt inside a bulk response."""

    student_email: str
    student_name:  str
    email_log_id:  uuid.UUID
    status:        EmailStatus


class BulkEmailResponse(_BaseSchema):
    """
    Returned immediately after a bulk email request is queued.
    Contains one receipt per student.
    """

    total_queued:  int
    total_failed:  int
    items:         list[BulkEmailDispatchItem]
    message:       str


class EmailStatusResponse(_BaseSchema):
    """
    Returned by GET /api/v1/email/status/{id}.
    Reflects the current state of a single email log row.
    """

    email_log_id:    uuid.UUID
    student_name:    str
    student_email:   str
    exam_name:       str
    status:          EmailStatus
    provider:        Optional[EmailProvider]
    retry_count:     int
    max_retries:     int
    error_message:   Optional[str]
    queued_at:       datetime
    sent_at:         Optional[datetime]
    next_retry_at:   Optional[datetime]
    provider_msg_id: Optional[str]


# ═══════════════════════════════════════════════════════════════════════════════
# INTERNAL — Celery task payload
# ═══════════════════════════════════════════════════════════════════════════════


class EmailTaskPayload(_BaseSchema):
    """
    Serialised as JSON and passed to Celery tasks.
    All field types must be JSON-serialisable (str / float / bool / list / dict).
    UUIDs are stored as str to survive JSON serialisation round-trips.
    """

    email_log_id: str
    attach_pdf:   bool

    student_name:  str
    student_email: str
    roll_number:   Optional[str] = None
    class_name:    Optional[str] = None
    exam_name:     str
    subject:       Optional[str] = None
    exam_date:     Optional[str] = None
    marks:         float
    max_marks:     float
    percentage:    float
    grade:         str
    teacher_name:  Optional[str] = None

    # Feedback serialised as flat dicts (avoids nested Pydantic in Celery JSON)
    strengths:       list[str] = Field(default_factory=list)
    weaknesses:      list[str] = Field(default_factory=list)
    suggestions:     list[str] = Field(default_factory=list)
    teacher_comment: str = ""

    reply_to:     Optional[str] = None
    exam_context: Optional[str] = None
    template_name: str = "result_email.html"   # Jinja2 template to render

    @classmethod
    def from_request(
        cls,
        log_id: uuid.UUID,
        req:    SendResultEmailRequest,
    ) -> "EmailTaskPayload":
        s = req.student
        fb = s.feedback or AIFeedbackPayload()
        return cls(
            email_log_id=str(log_id),
            attach_pdf=req.attach_pdf,
            student_name=s.student_name,
            student_email=str(s.student_email),
            roll_number=s.roll_number,
            class_name=s.class_name,
            exam_name=s.exam_name,
            subject=s.subject,
            exam_date=s.exam_date,
            marks=s.marks,
            max_marks=s.max_marks,
            percentage=s.percentage,
            grade=s.grade,
            teacher_name=s.teacher_name,
            strengths=fb.strengths,
            weaknesses=fb.weaknesses,
            suggestions=fb.suggestions,
            teacher_comment=fb.teacher_comment,
            reply_to=str(req.reply_to) if req.reply_to else None,
        )

    @classmethod
    def from_student_payload(
        cls,
        log_id:       uuid.UUID,
        student:      StudentResultPayload,
        attach_pdf:   bool,
        exam_context: Optional[str] = None,
    ) -> "EmailTaskPayload":
        fb = student.feedback or AIFeedbackPayload()
        return cls(
            email_log_id=str(log_id),
            attach_pdf=attach_pdf,
            student_name=student.student_name,
            student_email=str(student.student_email),
            roll_number=student.roll_number,
            class_name=student.class_name,
            exam_name=student.exam_name,
            subject=student.subject,
            exam_date=student.exam_date,
            marks=student.marks,
            max_marks=student.max_marks,
            percentage=student.percentage,
            grade=student.grade,
            teacher_name=student.teacher_name,
            strengths=fb.strengths,
            weaknesses=fb.weaknesses,
            suggestions=fb.suggestions,
            teacher_comment=fb.teacher_comment,
            exam_context=exam_context,
        )


# ═══════════════════════════════════════════════════════════════════════════════
# DIRECT-SEND SCHEMAS  (BackgroundTasks-based, no Celery)
# Used by services/email_service.py and api/email.py POST /send-result
# ═══════════════════════════════════════════════════════════════════════════════


class DirectSendRequest(_BaseSchema):
    """
    Simplified request body for POST /api/v1/email/send-result.

    Designed for the post-evaluation workflow where a teacher sends one
    student's result immediately — no Celery or Redis required.

    Example
    -------
    {
        "student_email": "student@example.com",
        "student_name":  "John",
        "exam_name":     "Unit Test 1",
        "marks":         87,
        "max_marks":     100,
        "percentage":    87.0,
        "grade":         "A",
        "feedback":      "Good attempt — revise chapter 4 for full marks.",
        "attachment":    "result.xlsx",
        "attach_pdf":    true
    }
    """

    student_email: Annotated[
        EmailStr,
        Field(description="Student's email address.", examples=["student@example.com"]),
    ]

    student_name: Annotated[
        str,
        Field(min_length=1, max_length=150, description="Student's full name.", examples=["John Doe"]),
    ]

    exam_name: Annotated[
        str,
        Field(default="Exam", min_length=1, max_length=200, description="Exam or test name.", examples=["Unit Test 1"]),
    ]

    marks: Annotated[
        float,
        Field(ge=0, description="Marks obtained by the student.", examples=[87]),
    ]

    max_marks: Annotated[
        float,
        Field(default=100.0, gt=0, description="Maximum marks available.", examples=[100]),
    ]

    percentage: Annotated[
        float,
        Field(
            default=0.0,
            ge=0.0,
            le=100.0,
            description="Score as a percentage.  Auto-calculated from marks/max_marks when 0.",
            examples=[87.0],
        ),
    ]

    grade: Annotated[
        str,
        Field(max_length=5, description="Letter grade (A+, A, B+, B, C, D, F).", examples=["A"]),
    ]

    # ── Optional fields ───────────────────────────────────────────────────────

    subject: Annotated[
        Optional[str],
        Field(default=None, max_length=100, description="Subject name.", examples=["Science"]),
    ]

    class_name: Annotated[
        Optional[str],
        Field(default=None, max_length=100, description="Class or section.", examples=["Class 10 A"]),
    ]

    roll_number: Annotated[
        Optional[str],
        Field(default=None, max_length=50, description="Student's roll number.", examples=["R10001"]),
    ]

    feedback: Annotated[
        Optional[str],
        Field(
            default=None,
            max_length=500,
            description="One-line AI feedback to include in the email body.",
            examples=["Good attempt — revise chapter 4 for full marks."],
        ),
    ]

    attachment: Annotated[
        Optional[str],
        Field(
            default=None,
            max_length=200,
            description=(
                "Filename hint for the result attachment (e.g. 'result.xlsx').  "
                "The actual file is generated server-side; this field is used only "
                "for the email subject / body reference."
            ),
            examples=["result.xlsx"],
        ),
    ]

    attach_pdf: Annotated[
        bool,
        Field(
            default=True,
            description="When true, a PDF result report is generated and attached.",
        ),
    ]

    teacher_name: Annotated[
        Optional[str],
        Field(default=None, max_length=150, description="Signing teacher's name in the email footer."),
    ]

    # Auto-calculate percentage if omitted or zero
    @field_validator("percentage", mode="before")
    @classmethod
    def _auto_pct(cls, v: Any, info: Any) -> float:
        try:
            pct = float(v)
        except (TypeError, ValueError):
            pct = 0.0
        if pct == 0.0:
            data = info.data if hasattr(info, "data") else {}
            marks     = float(data.get("marks", 0) or 0)
            max_marks = float(data.get("max_marks", 100) or 100)
            if max_marks > 0:
                return round(marks / max_marks * 100, 2)
        return pct


class DirectSendResponse(_BaseSchema):
    """
    Response for POST /api/v1/email/send-result.

    Returned immediately — the email is sent asynchronously in the background.

    Example
    -------
    {
        "status":  "success",
        "message": "Email queued for delivery to student@example.com.",
        "task_id": "550e8400-e29b-41d4-a716-446655440000"
    }
    """

    status:  str = Field(default="success", examples=["success"])
    message: str = Field(default="Email sent successfully", examples=["Email queued for delivery to student@example.com."])
    task_id: Annotated[
        Optional[str],
        Field(
            default=None,
            description="Unique task ID for tracking delivery in server logs.",
            examples=["550e8400-e29b-41d4-a716-446655440000"],
        ),
    ]


class BulkDirectSendRequest(_BaseSchema):
    """
    Request body for POST /api/v1/email/send-bulk-result.

    Accepts a list of student results and sends each email via
    FastAPI BackgroundTasks (no Celery required).

    Maximum 200 students per request.  For larger classes use multiple requests
    or the Celery-based POST /email/send-bulk-email endpoint.
    """

    exam_name: Annotated[
        str,
        Field(min_length=1, max_length=200, description="Exam name shown in every email.", examples=["Unit Test 1"]),
    ]

    class_name: Annotated[
        Optional[str],
        Field(default=None, max_length=100, description="Class or batch name.", examples=["Class 10 A"]),
    ]

    subject: Annotated[
        Optional[str],
        Field(default=None, max_length=100, description="Subject name.", examples=["Science"]),
    ]

    attach_pdf: Annotated[
        bool,
        Field(default=True, description="Attach PDF report for every student."),
    ]

    students: Annotated[
        list[DirectSendRequest],
        Field(
            min_length=1,
            max_length=200,
            description="List of students to email (max 200 per request).",
        ),
    ]


class BulkDirectSendResponse(_BaseSchema):
    """
    Response for POST /api/v1/email/send-bulk-result.

    Returned immediately — all emails are sent concurrently in the background.
    """

    status:    str = Field(default="success", examples=["success"])
    message:   str
    total:     Annotated[int, Field(ge=0, description="Total number of students in the request.")]
    queued:    Annotated[int, Field(ge=0, description="Number of emails successfully queued.")]
    task_ids:  Annotated[list[str], Field(description="One task ID per student for log tracking.")]
    queued_at: Annotated[str, Field(description="ISO-8601 UTC timestamp when the batch was queued.")]
