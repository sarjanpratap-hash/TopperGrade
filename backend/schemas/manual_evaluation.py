"""
schemas/manual_evaluation.py

Pydantic v2 schemas for the Manual Evaluation API.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


from core.grading import PASS_THRESHOLD_PCT, letter_grade as compute_grade


def compute_summary(questions: list[QuestionItem]) -> tuple[float, float, float, str, str]:
    """Return (total_awarded, total_max, percentage, grade, pass_fail)."""
    total_awarded = sum(float(q.awarded) for q in questions)
    total_max     = sum(float(q.max_marks) for q in questions)
    pct           = round((total_awarded / total_max * 100), 2) if total_max > 0 else 0.0
    grade         = compute_grade(pct)
    pass_fail     = "Pass" if pct >= PASS_THRESHOLD_PCT else "Fail"
    return total_awarded, total_max, pct, grade, pass_fail


# ─── Base ─────────────────────────────────────────────────────────────────────

class _Base(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        populate_by_name=True,
        str_strip_whitespace=True,
    )


# ─── Question ─────────────────────────────────────────────────────────────────

_QUESTION_STATUS = ("correct", "partial", "incorrect", "")

class QuestionItem(_Base):
    """One question row in a manual evaluation."""

    number:        Annotated[int,   Field(ge=1, le=500)]
    max_marks:     Annotated[float, Field(ge=0.0, le=10_000.0)]
    awarded:       Annotated[float, Field(ge=0.0, le=10_000.0)]
    feedback:      str = ""
    teacher_notes: str = ""
    status:        str = ""   # "correct" | "partial" | "incorrect" | ""

    @field_validator("status")
    @classmethod
    def validate_status(cls, v: str) -> str:
        if v not in _QUESTION_STATUS:
            raise ValueError(f"status must be one of {_QUESTION_STATUS}, got {v!r}")
        return v

    @model_validator(mode="after")
    def awarded_lte_max(self) -> "QuestionItem":
        if self.awarded > self.max_marks:
            raise ValueError(
                f"Q{self.number}: awarded ({self.awarded}) cannot exceed "
                f"max_marks ({self.max_marks})."
            )
        return self


# ─── Request schemas ──────────────────────────────────────────────────────────

class ManualEvaluationSave(_Base):
    """
    POST /api/v1/manual-evaluation — create or replace evaluation for a sheet.
    """
    sheet_id:       str

    # Student info
    student_name:   Optional[str] = None
    roll_number:    Optional[str] = None
    class_name:     Optional[str] = None
    section:        Optional[str] = None
    subject:        Optional[str] = None
    exam_name:      Optional[str] = None
    teacher_name:   Optional[str] = None
    teacher_email:  Optional[str] = None
    student_email:  Optional[str] = None
    evaluation_date: Optional[date] = None
    exam_id:        Optional[str] = None

    questions: list[QuestionItem] = Field(default_factory=list)
    notes:     Optional[str] = None
    status:    Annotated[str, Field(pattern="^(draft|saved)$")] = "saved"


class ManualEvaluationUpdate(_Base):
    """
    PATCH /api/v1/manual-evaluation/{eval_id} — partial update.
    All fields optional.
    """
    student_name:   Optional[str] = None
    roll_number:    Optional[str] = None
    class_name:     Optional[str] = None
    section:        Optional[str] = None
    subject:        Optional[str] = None
    exam_name:      Optional[str] = None
    teacher_name:   Optional[str] = None
    teacher_email:  Optional[str] = None
    student_email:  Optional[str] = None
    evaluation_date: Optional[date] = None
    exam_id:        Optional[str] = None

    questions: Optional[list[QuestionItem]] = None
    notes:     Optional[str] = None
    status:    Optional[Annotated[str, Field(pattern="^(draft|saved)$")]] = None


# ─── Response schemas ─────────────────────────────────────────────────────────

class ManualEvaluationResponse(_Base):
    """Full evaluation response including computed totals."""

    id:              str
    sheet_id:        str
    teacher_id:      Optional[str]

    student_name:    Optional[str]
    roll_number:     Optional[str]
    class_name:      Optional[str]
    section:         Optional[str]
    subject:         Optional[str]
    exam_name:       Optional[str]
    teacher_name:    Optional[str]
    teacher_email:   Optional[str]
    student_email:   Optional[str] = None
    evaluation_date: Optional[date]
    exam_id:         Optional[str] = None
    evaluation_job_id: Optional[str] = None
    upload_date:     Optional[datetime] = None
    ai_status:       Optional[str] = None

    questions:     list[QuestionItem]
    total_awarded: float
    total_max:     float
    percentage:    float
    grade:         str
    pass_fail:     str
    status:        str
    notes:         Optional[str]
    created_at:    datetime
    updated_at:    datetime


class ManualEvaluationSaveResponse(_Base):
    message:    str
    evaluation: ManualEvaluationResponse


class ManualEvaluationListItem(_Base):
    """Row in the manual-evaluation picker for AI Evaluation."""
    id:                str
    sheet_id:          str
    student_name:      Optional[str] = None
    roll_number:       Optional[str] = None
    exam_name:         Optional[str] = None
    subject:           Optional[str] = None
    class_name:        Optional[str] = None
    upload_date:       Optional[datetime] = None
    status:            str
    evaluation_job_id: Optional[str] = None
    ai_status:         Optional[str] = None


class ManualEvaluationListResponse(_Base):
    total:     int
    page:      int
    page_size: int
    pages:     int
    items:     list[ManualEvaluationListItem]
