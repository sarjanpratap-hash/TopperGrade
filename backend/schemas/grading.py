"""
backend/schemas/grading.py

Pydantic v2 request and response schemas for the AI Grading module.

Schemas are organised in four groups:
  1. Enums        – QuestionType, GradeLevel
  2. Request      – GradeRequest (data coming IN)
  3. Sub-models   – ComponentScores, FeedbackDetail (nested response parts)
  4. Response     – GradingResponse (data going OUT)
"""

from enum import Enum
from typing import Annotated, Any, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


# ═══════════════════════════════════════════════════════════════════════════════
# ENUMS
# ═══════════════════════════════════════════════════════════════════════════════


class QuestionType(str, Enum):
    """
    Controls the scoring weight profile applied during grading.

    SHORT_ANSWER — factual recall; keyword coverage weighted most heavily.
    LONG_ANSWER  — structured explanation; semantic depth weighted most heavily.
    ESSAY        — extended argument; grammar and coherence weighted most heavily.
    """

    SHORT_ANSWER = "short_answer"
    LONG_ANSWER  = "long_answer"
    ESSAY        = "essay"


class GradeLevel(str, Enum):
    """
    Standard Indian examination grade scale.

    The `str` mixin makes values directly JSON-serialisable and comparable
    to plain strings without calling .value.

    Mapping (applied in GradingService._assign_grade):
        A+  ≥ 90 %
        A   ≥ 80 %
        B+  ≥ 70 %
        B   ≥ 60 %
        C   ≥ 50 %
        D   ≥ 40 %
        F   < 40 %
    """

    A_PLUS = "A+"
    A      = "A"
    B_PLUS = "B+"
    B      = "B"
    C      = "C"
    D      = "D"
    F      = "F"


# ─── Shared base config ────────────────────────────────────────────────────────


class _BaseSchema(BaseModel):
    """
    Common Pydantic v2 configuration shared by every schema in this module.

    - from_attributes    : enables construction from SQLAlchemy ORM instances
    - populate_by_name   : accepts both field name and alias in input
    - str_strip_whitespace: automatically strips leading/trailing whitespace
    """

    model_config = ConfigDict(
        from_attributes=True,
        populate_by_name=True,
        str_strip_whitespace=True,
    )


# ═══════════════════════════════════════════════════════════════════════════════
# REQUEST SCHEMA
# ═══════════════════════════════════════════════════════════════════════════════


class GradeRequest(_BaseSchema):
    """
    Payload for POST /api/v1/grading/grade-answer.

    Example JSON
    ------------
    {
        "student_answer":  "Photosynthesis converts sunlight into glucose ...",
        "official_answer": "Photosynthesis is the process by which plants ...",
        "max_marks":       10,
        "question_type":   "short_answer",
        "question_text":   "Explain the process of photosynthesis."
    }

    Notes
    -----
    - `question_text` is optional context used to compute answer relevance.
      When omitted, relevance is measured against `official_answer` alone.
    - Both answer fields are sanitised (whitespace collapsed, stripped).
    - `max_marks` accepts integers 1–100 and floats for fractional-mark schemes
      (e.g. 2.5 marks per sub-question).
    """

    student_answer: Annotated[
        str,
        Field(
            min_length=1,
            max_length=5_000,
            description=(
                "The student's written answer.  "
                "Accepts plain text up to 5 000 characters."
            ),
            examples=["Photosynthesis converts sunlight into glucose using chlorophyll."],
        ),
    ]

    official_answer: Annotated[
        str,
        Field(
            min_length=1,
            max_length=5_000,
            description=(
                "The model / teacher's official answer used as the grading reference.  "
                "Should be a complete, correct answer for the question."
            ),
            examples=[
                "Photosynthesis is the process by which plants use sunlight, water, and "
                "carbon dioxide to produce oxygen and energy in the form of glucose."
            ],
        ),
    ]

    max_marks: Annotated[
        float,
        Field(
            ge=1,
            le=100,
            description="Maximum marks this question is worth.  Accepts floats (e.g. 2.5).",
            examples=[10],
        ),
    ]

    question_type: Annotated[
        QuestionType,
        Field(
            default=QuestionType.SHORT_ANSWER,
            description=(
                "Type of question — affects the scoring weight profile.  "
                "short_answer: keyword-heavy.  "
                "long_answer: semantic-heavy.  "
                "essay: grammar-heavy."
            ),
            examples=["short_answer"],
        ),
    ]

    question_text: Annotated[
        Optional[str],
        Field(
            default=None,
            max_length=1_000,
            description=(
                "Original question text (optional).  "
                "When provided it is used to compute answer-relevance score.  "
                "When absent, relevance is derived from the official answer."
            ),
            examples=["Explain the process of photosynthesis."],
        ),
    ]

    # ── Validators ────────────────────────────────────────────────────────────

    @field_validator("student_answer", "official_answer", mode="before")
    @classmethod
    def normalise_answer(cls, v: Any) -> str:
        """
        Collapse internal whitespace to single spaces and strip the string.
        This prevents trivially different whitespace from affecting scores.
        """
        if isinstance(v, str):
            return " ".join(v.split())
        return v

    @model_validator(mode="after")
    def answers_not_identical(self) -> "GradeRequest":
        """
        Warn callers (via a validation error) when the student answer is a
        verbatim copy of the official answer — this almost certainly means
        a client-side bug rather than a genuine submission.
        """
        if self.student_answer.strip().lower() == self.official_answer.strip().lower():
            raise ValueError(
                "student_answer and official_answer are identical.  "
                "Did you accidentally submit the official answer as the student answer?"
            )
        return self


# ═══════════════════════════════════════════════════════════════════════════════
# RESPONSE SUB-MODELS
# ═══════════════════════════════════════════════════════════════════════════════


class ComponentScores(_BaseSchema):
    """
    Breakdown of individual scoring dimensions.

    All values are normalised to the range [0.0, 1.0].
    Included in the API response so teachers and developers can audit
    how the final mark was computed.

    semantic_similarity — cosine similarity between sentence-transformer embeddings.
    keyword_coverage    — fraction of official-answer keywords present in student answer.
    grammar_score       — 1.0 = no grammar/spelling errors detected.
    relevance_score     — combined measure of topical relevance.
    """

    semantic_similarity: Annotated[
        float,
        Field(ge=0.0, le=1.0, description="Embedding cosine similarity (0–1)."),
    ]
    keyword_coverage: Annotated[
        float,
        Field(ge=0.0, le=1.0, description="Fraction of official keywords matched (0–1)."),
    ]
    grammar_score: Annotated[
        float,
        Field(ge=0.0, le=1.0, description="Grammar and spelling quality score (0–1)."),
    ]
    relevance_score: Annotated[
        float,
        Field(ge=0.0, le=1.0, description="Combined topical relevance score (0–1)."),
    ]


class FeedbackDetail(_BaseSchema):
    """
    Human-readable qualitative feedback generated from component scores.

    strengths       — aspects of the answer that are correct / well-expressed.
    weaknesses      — missing concepts, factual errors, or weak areas.
    suggestions     — actionable tips for improving the answer.
    teacher_comment — single-sentence summary a teacher could use verbatim.
    """

    strengths: Annotated[
        list[str],
        Field(
            description="Positive aspects of the student's answer.",
            examples=[["Good understanding of the basic concept."]],
        ),
    ]

    weaknesses: Annotated[
        list[str],
        Field(
            description="Gaps, errors, or missing points in the student's answer.",
            examples=[["Missing mention of chlorophyll's role."]],
        ),
    ]

    suggestions: Annotated[
        list[str],
        Field(
            description="Actionable tips to score higher on this type of question.",
            examples=[["Include specific biological terms from the syllabus."]],
        ),
    ]

    teacher_comment: Annotated[
        str,
        Field(
            description="A single concise teacher-level comment summarising performance.",
            examples=["Good attempt — revise the light-dependent reactions for full marks."],
        ),
    ]


# ═══════════════════════════════════════════════════════════════════════════════
# RESPONSE SCHEMA
# ═══════════════════════════════════════════════════════════════════════════════


class GradingResponse(_BaseSchema):
    """
    Complete grading result returned by POST /api/v1/grading/grade-answer.

    Example JSON
    ------------
    {
        "marks":      8.0,
        "max_marks":  10.0,
        "percentage": 80.0,
        "grade":      "A",
        "confidence": 0.92,
        "feedback": {
            "strengths":        ["..."],
            "weaknesses":       ["..."],
            "suggestions":      ["..."],
            "teacher_comment":  "..."
        },
        "component_scores": {
            "semantic_similarity": 0.88,
            "keyword_coverage":    0.75,
            "grammar_score":       0.95,
            "relevance_score":     0.82
        }
    }
    """

    marks: Annotated[
        float,
        Field(
            ge=0.0,
            description="Marks awarded to the student (can be fractional).",
            examples=[8.0],
        ),
    ]

    max_marks: Annotated[
        float,
        Field(
            ge=1,
            description="Maximum marks this question is worth.",
            examples=[10.0],
        ),
    ]

    percentage: Annotated[
        float,
        Field(
            ge=0.0,
            le=100.0,
            description="Score expressed as a percentage (0–100).",
            examples=[80.0],
        ),
    ]

    grade: Annotated[
        GradeLevel,
        Field(
            description="Letter grade derived from the percentage score.",
            examples=["A"],
        ),
    ]

    confidence: Annotated[
        float,
        Field(
            ge=0.0,
            le=1.0,
            description=(
                "Model confidence in the grading result (0–1).  "
                "Higher values indicate greater agreement between scoring components."
            ),
            examples=[0.92],
        ),
    ]

    feedback: Annotated[
        FeedbackDetail,
        Field(description="Qualitative feedback generated from the component scores."),
    ]

    component_scores: Annotated[
        ComponentScores,
        Field(
            description=(
                "Per-dimension score breakdown for transparency and audit.  "
                "All values normalised to [0, 1]."
            ),
        ),
    ]
