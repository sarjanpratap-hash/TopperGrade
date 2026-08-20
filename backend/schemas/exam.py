"""
schemas/exam.py

Pydantic v2 schemas for the Exam Management module.

Schema groups
-------------
1. ExamQuestionItem      — one question in a create/update payload
2. ExamCreate            — POST /exams body
3. ExamUpdate            — PUT /exams/{id} body (all fields optional)
4. ExamQuestionResponse  — serialised question returned in API responses
5. ExamResponse          — full exam record returned by API
6. ExamListItem          — compact row for the list view
7. ExamListResponse      — paginated list
8. OcrResponse           — result of POST /exams/{id}/ocr
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Annotated, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator


class _Base(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        populate_by_name=True,
        str_strip_whitespace=True,
    )


# ─── Question ─────────────────────────────────────────────────────────────────

_DIFFICULTY_VALUES = {"easy", "medium", "hard"}


class ExamQuestionItem(_Base):
    """One question in a create / replace-all payload."""

    question_number: Annotated[int,   Field(ge=1, description="1-based question number.")]
    question_text:   Optional[str]  = Field(default=None, max_length=4000, description="Question stem from paper.")
    correct_answer:  Annotated[str,   Field(max_length=2000, description="Expected answer or key points.")]
    max_marks:       Annotated[float, Field(ge=0, description="Maximum marks for this question.")]
    notes:           Optional[str]  = Field(default=None, max_length=1000)

    # AI-ready fields
    keywords:      Optional[str] = Field(
        default=None,
        description="JSON array of scoring keywords, e.g. '[\"force\",\"mass\"]'.",
    )
    difficulty:    str            = Field(
        default="medium",
        description="Difficulty level: easy | medium | hard.",
    )
    teacher_notes: Optional[str] = Field(default=None, max_length=2000)
    page_number:   Optional[int] = Field(
        default=None, ge=1,
        description="PDF page (1-based) where this question appears.",
    )
    topic:         Optional[str] = Field(default=None, max_length=300)
    chapter:       Optional[str] = Field(default=None, max_length=300)
    ocr_confidence: Optional[float] = Field(
        default=None, ge=0, le=100,
        description="OCR confidence score 0–100. Null = manually created, not from OCR.",
    )

    @field_validator("correct_answer", mode="before")
    @classmethod
    def _normalise_answer(cls, v):
        return str(v).strip() if v is not None else ""

    @field_validator("difficulty", mode="before")
    @classmethod
    def _normalise_difficulty(cls, v):
        v = str(v).strip().lower() if v else "medium"
        return v if v in _DIFFICULTY_VALUES else "medium"

    @field_validator("keywords", mode="before")
    @classmethod
    def _normalise_keywords(cls, v):
        if v is None:
            return None
        if isinstance(v, list):
            return json.dumps(v)
        return str(v).strip() or None


class ExamQuestionResponse(_Base):
    """A question as stored in the database (returned by the API)."""

    id:              str
    exam_id:         str
    question_number: int
    question_text:   Optional[str]   = None
    correct_answer:  str
    max_marks:       float
    notes:           Optional[str]   = None
    keywords:        Optional[str]   = None
    difficulty:      str
    teacher_notes:   Optional[str]   = None
    page_number:     Optional[int]   = None
    topic:           Optional[str]   = None
    chapter:         Optional[str]   = None
    ocr_confidence:  Optional[float] = None
    created_at:      datetime
    updated_at:      datetime


# ─── Exam create / update ──────────────────────────────────────────────────────

_STATUS_VALUES = {"draft", "active", "ready", "archived"}


class ExamCreate(_Base):
    """Body for POST /exams."""

    exam_name:     Annotated[str,   Field(min_length=1, max_length=300)]
    subject:       Annotated[str,   Field(min_length=1, max_length=200)]
    class_name:    Annotated[str,   Field(min_length=1, max_length=100)]
    total_marks:   Annotated[float, Field(ge=0, le=10_000, default=100.0)]
    academic_year: Annotated[str,   Field(max_length=20, default="")] = ""
    instructions:  Optional[str]   = Field(default=None, max_length=5000)

    questions: list[ExamQuestionItem] = Field(default_factory=list)

    @field_validator("academic_year", mode="before")
    @classmethod
    def _clean_year(cls, v):
        return str(v).strip() if v else ""


class ExamUpdate(_Base):
    """Body for PUT /exams/{id} — all fields optional."""

    exam_name:     Optional[str]   = Field(default=None, min_length=1, max_length=300)
    subject:       Optional[str]   = Field(default=None, min_length=1, max_length=200)
    class_name:    Optional[str]   = Field(default=None, min_length=1, max_length=100)
    total_marks:   Optional[float] = Field(default=None, ge=0, le=10_000)
    academic_year: Optional[str]   = Field(default=None, max_length=20)
    instructions:  Optional[str]   = Field(default=None, max_length=5000)
    status:        Optional[str]   = None
    pipeline_stage: Optional[str]  = None

    questions: Optional[list[ExamQuestionItem]] = None

    @field_validator("status", mode="before")
    @classmethod
    def _check_status(cls, v):
        if v is not None and v not in _STATUS_VALUES:
            raise ValueError(f"status must be one of {_STATUS_VALUES}")
        return v


# ─── Responses ────────────────────────────────────────────────────────────────

class ExamResponse(_Base):
    """Full exam record including questions."""

    id:            str
    teacher_id:    str
    exam_name:     str
    subject:       str
    class_name:    str
    total_marks:   float
    academic_year: str
    instructions:  Optional[str] = None
    status:        str
    pipeline_stage: str
    has_answer_key: bool
    has_question_paper: bool = False
    answer_key_original: Optional[str] = None
    answer_key_pages:    Optional[int] = None
    question_paper_original: Optional[str] = None
    question_paper_pages:    Optional[int] = None
    ocr_status:    str
    question_count: int
    questions:     list[ExamQuestionResponse] = Field(default_factory=list)
    created_at:    datetime
    updated_at:    datetime


class ExamListItem(_Base):
    """Compact row for the exams list page."""

    id:            str
    exam_name:     str
    subject:       str
    class_name:    str
    total_marks:   float
    academic_year: str
    status:        str
    pipeline_stage: str
    has_answer_key: bool
    has_question_paper: bool = False
    ocr_status:    str
    question_count: int
    created_at:    datetime
    updated_at:    datetime


class ExamListResponse(_Base):
    """Paginated list of exams."""

    total:     int
    page:      int
    page_size: int
    pages:     int
    exams:     list[ExamListItem]


class OcrResponse(_Base):
    """Result of POST /exams/{id}/ocr — updated exam after mock OCR."""

    exam:             ExamResponse
    pages_detected:   int
    questions_created: int
    message:          str
