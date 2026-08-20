"""
backend/schemas/evaluation_job.py

Pydantic schemas for the AI Evaluation Pipeline.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, List, Optional

from pydantic import BaseModel, field_validator


# ─── Base ─────────────────────────────────────────────────────────────────────

class _Base(BaseModel):
    model_config = {"from_attributes": True}


# ─── Per-question result ───────────────────────────────────────────────────────

class EvalQuestionResult(_Base):
    """One AI-graded question result."""
    question_number: int
    max_marks:       float
    awarded_marks:   float
    correct_answer:  str
    student_answer:  str
    feedback:        str
    confidence:      float  # 0–100
    # Optional semantic grading fields (backward compatible — older rows omit these)
    percentage:      Optional[float] = None
    strengths:       Optional[List[str]] = None
    mistakes:        Optional[List[str]] = None
    reasoning:       Optional[str] = None
    needs_teacher_review: Optional[bool] = None
    mapping_confidence: Optional[float] = None  # 0–100 answer-to-question mapping
    missing_points:  Optional[List[str]] = None
    suggested_improvement: Optional[str] = None

    @field_validator("awarded_marks")
    @classmethod
    def cap_awarded(cls, v: float, info) -> float:
        mx = info.data.get("max_marks")
        if mx is not None and v > mx:
            return round(mx, 1)
        return round(max(0, v), 1)


# ─── Update payload (teacher edits) ───────────────────────────────────────────

class EvalJobUpdate(_Base):
    """Fields the teacher may update on an EvaluationJob."""
    student_name:     Optional[str] = None
    student_roll:     Optional[str] = None
    student_class:    Optional[str] = None
    student_section:  Optional[str] = None
    question_results: Optional[List[EvalQuestionResult]] = None
    status:           Optional[str] = None

    @field_validator("status")
    @classmethod
    def check_status(cls, v: Optional[str]) -> Optional[str]:
        valid = {
            "uploaded", "ocr_processing", "ocr_complete",
            "ai_evaluating", "ready_for_review", "needs_teacher_review",
            "completed", "failed",
        }
        if v is not None and v not in valid:
            raise ValueError(f"Invalid status: {v!r}")
        return v


# ─── Response schemas ──────────────────────────────────────────────────────────

class EvalJobResponse(_Base):
    """Full evaluation job detail (single GET / after create)."""
    id:               str
    teacher_id:       str
    exam_id:          str
    exam_name:        Optional[str]  = None
    student_name:     Optional[str]  = None
    student_roll:     Optional[str]  = None
    student_class:    Optional[str]  = None
    student_section:  Optional[str]  = None
    original_filename: Optional[str] = None
    display_name:      Optional[str] = None
    total_marks:      Optional[float] = None
    max_marks:        Optional[float] = None
    percentage:       Optional[float] = None
    grade:            Optional[str]   = None
    pass_fail:        Optional[str]   = None
    status:           str
    error_message:    Optional[str]   = None
    question_results: Optional[List[EvalQuestionResult]] = None
    manual_evaluation_id: Optional[str] = None
    sheet_id:             Optional[str] = None
    subject:              Optional[str] = None
    created_at:       datetime
    updated_at:       datetime


class EvalJobListItem(_Base):
    """Lighter representation used in list views."""
    id:               str
    exam_id:          str
    exam_name:        Optional[str]  = None
    student_name:     Optional[str]  = None
    student_roll:     Optional[str]  = None
    original_filename: Optional[str] = None
    display_name:      Optional[str] = None
    total_marks:      Optional[float] = None
    max_marks:        Optional[float] = None
    percentage:       Optional[float] = None
    grade:            Optional[str]   = None
    pass_fail:        Optional[str]   = None
    status:           str
    created_at:       datetime
    updated_at:       datetime


class EvalJobListResponse(_Base):
    """Paginated list of evaluation jobs."""
    total:     int
    page:      int
    page_size: int
    pages:     int
    jobs:      List[EvalJobListItem]


class EvalRunResponse(_Base):
    """Returned after running AI evaluation on a job."""
    message:  str
    job:      EvalJobResponse


# ─── Question mapping (manual review) ─────────────────────────────────────────

class AnswerBlockItem(_Base):
    block_id: str
    text: str
    page: int = 1
    detected_label: Optional[str] = None
    detected_q_number: Optional[int] = None
    ocr_confidence: float = 0.0
    source: str = ""


class QuestionMappingItem(_Base):
    question_number: int
    question_text: Optional[str] = None
    answer_block_id: Optional[str] = None
    answer_text: str = ""
    confidence_pct: int = 0
    needs_review: bool = False
    mapping_method: str = ""


class MappingAssignment(_Base):
    question_number: int
    block_id: Optional[str] = None
    answer_text: Optional[str] = None


class MappingUpdateRequest(_Base):
    assignments: List[MappingAssignment]
    regrade: bool = True


class MappingResponse(_Base):
    job_id: str
    blocks: List[AnswerBlockItem]
    mappings: List[QuestionMappingItem]
    structured_questions: List[Any] = []
    global_confidence_pct: int = 0
    unanswered: List[int] = []
    audit_log: List[str] = []
