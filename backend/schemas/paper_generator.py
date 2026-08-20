"""Pydantic schemas for AI Exam Paper Generator."""

from __future__ import annotations

import json
from datetime import date, datetime
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator


class _Base(BaseModel):
    model_config = ConfigDict(from_attributes=True, str_strip_whitespace=True)


# ─── Step 1: Exam details ───────────────────────────────────────────────────

class PaperExamDetails(_Base):
    school_name: Optional[str] = None
    board: str = "CBSE"
    class_name: str = ""
    subject: str = ""
    exam_name: str = "Untitled Paper"
    exam_type: str = "Unit Test"
    academic_year: str = ""
    exam_date: Optional[date] = None
    duration_minutes: Optional[int] = Field(default=None, ge=5, le=600)
    max_marks: float = Field(default=100.0, ge=1)
    passing_marks: Optional[float] = Field(default=None, ge=0)
    language: str = "English"


class PaperCreate(PaperExamDetails):
    pass


class PaperUpdate(_Base):
    school_name: Optional[str] = None
    board: Optional[str] = None
    class_name: Optional[str] = None
    subject: Optional[str] = None
    exam_name: Optional[str] = None
    exam_type: Optional[str] = None
    academic_year: Optional[str] = None
    exam_date: Optional[date] = None
    duration_minutes: Optional[int] = None
    max_marks: Optional[float] = None
    passing_marks: Optional[float] = None
    language: Optional[str] = None
    wizard_step: Optional[int] = None
    difficulty_preset: Optional[str] = None
    difficulty_custom: Optional[dict[str, float]] = None
    bloom_distribution: Optional[dict[str, float]] = None
    question_types: Optional[list[dict[str, Any]]] = None
    generation_rules: Optional[dict[str, bool]] = None


# ─── Syllabus structure ───────────────────────────────────────────────────────

class SyllabusTopic(_Base):
    name: str
    learning_outcomes: list[str] = []
    weightage: Optional[float] = None


class SyllabusChapter(_Base):
    name: str
    topics: list[SyllabusTopic] = []
    weightage: Optional[float] = None


class SyllabusUnit(_Base):
    name: str
    chapters: list[SyllabusChapter] = []
    weightage: Optional[float] = None


class SyllabusStructure(_Base):
    units: list[SyllabusUnit] = []
    raw_topic_list: list[str] = []


class SyllabusManualSubmit(_Base):
    """Paste-only syllabus (alternative to file upload)."""
    manual_text: str = Field(min_length=1)


class SyllabusResponse(_Base):
    id: str
    original_filename: str
    file_type: str
    page_count: int
    status: str
    structure: Optional[SyllabusStructure] = None


# ─── Previous paper pattern ─────────────────────────────────────────────────────

class PaperPatternAnalysis(_Base):
    question_style: str = ""
    paper_structure: str = ""
    difficulty_trend: str = "balanced"
    marks_pattern: str = ""
    question_distribution: dict[str, int] = {}
    frequent_concepts: list[str] = []
    section_format: list[str] = []
    important_topics: list[str] = []
    avg_marks_per_question: float = 0.0


class PreviousPaperResponse(_Base):
    id: str
    original_filename: str
    file_type: str
    page_count: int
    status: str
    pattern: Optional[PaperPatternAnalysis] = None


# ─── Blueprint ──────────────────────────────────────────────────────────────────

class QuestionTypeSpec(_Base):
    type: str
    count: int = Field(ge=0)
    marks_each: float = Field(ge=0)
    total: float = 0.0

    @field_validator("total", mode="before")
    @classmethod
    def compute_total(cls, v: Any, info) -> float:
        if v:
            return float(v)
        data = info.data
        return round(float(data.get("count", 0)) * float(data.get("marks_each", 0)), 1)


class BlueprintUpdate(_Base):
    difficulty_preset: str = "balanced"
    difficulty_custom: Optional[dict[str, float]] = None
    bloom_distribution: Optional[dict[str, float]] = None
    question_types: list[QuestionTypeSpec] = []

    @field_validator("difficulty_custom")
    @classmethod
    def validate_difficulty_sum(cls, v: Optional[dict[str, float]]) -> Optional[dict[str, float]]:
        if v is None:
            return v
        total = sum(v.values())
        if abs(total - 100.0) > 0.5:
            raise ValueError(f"Difficulty custom percentages must sum to 100 (got {total})")
        return v


# ─── Questions ─────────────────────────────────────────────────────────────────

class GeneratedQuestionItem(_Base):
    id: Optional[str] = None
    question_number: int
    section: Optional[str] = None
    question_type: str = "short_answer"
    question_text: str
    correct_answer: Optional[str] = None
    model_answer: Optional[str] = None
    marking_scheme: Optional[str] = None
    keywords: Optional[list[str]] = None
    bloom_level: Optional[str] = None
    difficulty: str = "medium"
    unit: Optional[str] = None
    chapter: Optional[str] = None
    topic: Optional[str] = None
    max_marks: float = 1.0
    estimated_minutes: Optional[float] = None
    sort_order: int = 0


class QuestionsUpdate(_Base):
    questions: list[GeneratedQuestionItem]


# ─── Generation ────────────────────────────────────────────────────────────────

DEFAULT_GENERATION_RULES: dict[str, bool] = {
    "generate_new_questions": True,
    "cover_complete_syllabus": True,
    "avoid_duplicate_concepts": True,
    "include_hots": True,
    "include_competency": True,
    "include_application": True,
    "follow_previous_pattern": True,
    "balance_chapter_weightage": True,
    "balance_difficulty": True,
    "generate_answer_key": True,
    "generate_marking_scheme": True,
    "generate_keywords": True,
    "generate_model_answers": True,
    "generate_stepwise_marking": True,
    "estimate_solving_time": True,
}


class GenerateRequest(_Base):
    regenerate_all: bool = True
    section: Optional[str] = None
    question_id: Optional[str] = None


class GenerateResponse(_Base):
    paper_id: str
    questions_created: int
    message: str


# ─── Quality check ─────────────────────────────────────────────────────────────

class QualityCheckResult(_Base):
    score: float
    chapters_covered: bool
    difficulty_match: bool
    marks_correct: bool
    numbering_sequential: bool
    no_duplicates: bool
    no_repeated_concepts: bool
    no_outdated_topics: bool
    pattern_followed: bool
    suggestions: list[str] = []
    details: dict[str, Any] = {}


# ─── Paper responses ───────────────────────────────────────────────────────────

class PaperListItem(_Base):
    id: str
    exam_name: str
    subject: str
    class_name: str
    exam_type: str
    status: str
    wizard_step: int
    syllabus_ready: bool
    quality_score: Optional[float] = None
    question_count: int = 0
    max_marks: float
    created_at: datetime
    updated_at: datetime


class PaperListResponse(_Base):
    total: int
    papers: list[PaperListItem]


class PaperDetailResponse(_Base):
    id: str
    teacher_id: str
    school_name: Optional[str] = None
    board: str
    class_name: str
    subject: str
    exam_name: str
    exam_type: str
    academic_year: str
    exam_date: Optional[date] = None
    duration_minutes: Optional[int] = None
    max_marks: float
    passing_marks: Optional[float] = None
    language: str
    difficulty_preset: str
    difficulty_custom: Optional[dict[str, float]] = None
    bloom_distribution: Optional[dict[str, float]] = None
    question_types: list[QuestionTypeSpec] = []
    generation_rules: dict[str, bool] = Field(default_factory=lambda: dict(DEFAULT_GENERATION_RULES))
    wizard_step: int
    status: str
    syllabus_ready: bool
    quality_score: Optional[float] = None
    quality_report: Optional[QualityCheckResult] = None
    current_version: int
    linked_exam_id: Optional[str] = None
    syllabus: Optional[SyllabusResponse] = None
    previous_papers: list[PreviousPaperResponse] = []
    questions: list[GeneratedQuestionItem] = []
    created_at: datetime
    updated_at: datetime


class VersionItem(_Base):
    id: str
    version_number: int
    label: Optional[str] = None
    created_at: datetime


class SaveAsExamResponse(_Base):
    exam_id: str
    message: str


def parse_json_field(raw: Optional[str], default: Any = None) -> Any:
    if not raw:
        return default if default is not None else {}
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return default if default is not None else {}
