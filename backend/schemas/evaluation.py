"""
schemas/evaluation.py

Pydantic v2 request and response schemas for the AI Answer Sheet Evaluation Engine.

The evaluation engine differs from the single-question grading module:
  - It accepts the full OCR text of a student answer sheet + an answer key.
  - It automatically detects questions from both documents.
  - It grades every question and returns an aggregated paper-level result.

Typical flow
------------
    POST /api/v1/evaluation/evaluate
    ─── body ────────────────────────────────────────────────────────────────
    {
        "student_text":    "<full OCR text of student sheet>",
        "answer_key_text": "<full answer key text>",
        "total_max_marks": 100,
        "question_type":   "short_answer",
        "include_details": false
    }
    ─── response ────────────────────────────────────────────────────────────
    {
        "status":              "success",
        "total_marks":         87,
        "max_marks":           100,
        "percentage":          87.0,
        "grade":               "A",
        "questions_evaluated": 10,
        "processing_time_ms":  3420.0,
        "questions": [
            {
                "question":       "Q1",
                "marks_awarded":  8,
                "max_marks":      10,
                "feedback":       "Good explanation of the concept.",
                "percentage":     80.0,
                "grade":          "A"
            },
            …
        ]
    }
"""

from __future__ import annotations

from typing import Annotated, Optional

from pydantic import BaseModel, ConfigDict, Field

from schemas.grading import ComponentScores, GradeLevel, QuestionType


# ─── Shared config ────────────────────────────────────────────────────────────

class _Base(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        populate_by_name=True,
        str_strip_whitespace=True,
    )


# ═══════════════════════════════════════════════════════════════════════════════
# REQUEST
# ═══════════════════════════════════════════════════════════════════════════════

class EvaluationRequest(_Base):
    """
    Payload for POST /api/v1/evaluation/evaluate.

    Example
    -------
    {
        "student_text":    "Q1. Photosynthesis converts sunlight into glucose ...\\nQ2. Mitochondria is ...",
        "answer_key_text": "Q1. Photosynthesis is the process by which plants use light ...\\nQ2. Mitochondria is the powerhouse ...",
        "total_max_marks": 20,
        "question_type":   "short_answer",
        "include_details": false
    }
    """

    student_text: Annotated[
        str,
        Field(
            min_length=10,
            max_length=50_000,
            description=(
                "Full OCR-extracted text of the student's answer sheet.  "
                "Questions are detected automatically using standard markers "
                "(Q1, Q.1, 1., (1), Question 1, etc.)."
            ),
            examples=["Q1. Photosynthesis converts sunlight into glucose.\nQ2. Mitochondria is the powerhouse of the cell."],
        ),
    ]

    answer_key_text: Annotated[
        str,
        Field(
            min_length=10,
            max_length=50_000,
            description=(
                "Full text of the official answer key.  "
                "Must use the same question numbering scheme as the student sheet.  "
                "Questions found in the answer key but missing from the student sheet "
                "are awarded 0 marks."
            ),
            examples=["Q1. Photosynthesis is the process by which plants use sunlight, water, and CO2.\nQ2. Mitochondria is the powerhouse of the cell that generates ATP."],
        ),
    ]

    total_max_marks: Annotated[
        float,
        Field(
            ge=1,
            le=500,
            description=(
                "Total maximum marks for the entire paper.  "
                "Marks are distributed equally across detected questions unless "
                "`per_question_marks` is also provided."
            ),
            examples=[100],
        ),
    ]

    per_question_marks: Annotated[
        Optional[dict[str, float]],
        Field(
            default=None,
            description=(
                "Optional per-question mark overrides.  "
                "Keys are question numbers as strings (e.g. '1', '2', 'Q1').  "
                "Questions not listed here receive an equal share of the remaining marks."
            ),
            examples=[{"1": 10, "2": 5, "3": 15}],
        ),
    ]

    question_type: Annotated[
        QuestionType,
        Field(
            default=QuestionType.SHORT_ANSWER,
            description=(
                "Default question type used when auto-detection is not possible.  "
                "short_answer: keyword-heavy scoring.  "
                "long_answer: semantic-heavy scoring.  "
                "essay: grammar-heavy scoring."
            ),
            examples=["short_answer"],
        ),
    ]

    include_details: Annotated[
        bool,
        Field(
            default=False,
            description=(
                "When true, each QuestionResult includes `component_scores` "
                "(semantic similarity, keyword coverage, grammar, relevance) "
                "for detailed diagnostic insight."
            ),
        ),
    ]


# ═══════════════════════════════════════════════════════════════════════════════
# PER-QUESTION RESULT
# ═══════════════════════════════════════════════════════════════════════════════

class QuestionResult(_Base):
    """
    Evaluation result for a single detected question.

    Attributes
    ----------
    question        Detected question label (e.g. 'Q1', 'Q2').
    marks_awarded   Marks given (rounded to 2 d.p., capped at max_marks).
    max_marks       Maximum marks available for this question.
    feedback        One-sentence teacher-level comment summarising performance.
    percentage      Score as a percentage (0 – 100).
    grade           Letter grade for this question (A+, A, B+, B, C, D, F).
    component_scores
                    Included only when `include_details=true` in the request.
                    Contains semantic_similarity, keyword_coverage, grammar_score,
                    and relevance_score (all 0 – 1).
    student_answered
                    False when the question was detected in the answer key but
                    absent from the student sheet (0 marks awarded automatically).
    """

    question: Annotated[
        str,
        Field(description="Detected question label.", examples=["Q1"]),
    ]

    marks_awarded: Annotated[
        float,
        Field(
            ge=0.0,
            description="Marks awarded (0 when question was not attempted).",
            examples=[8.0],
        ),
    ]

    max_marks: Annotated[
        float,
        Field(ge=0.0, description="Maximum marks for this question.", examples=[10.0]),
    ]

    feedback: Annotated[
        str,
        Field(
            description="Short teacher-level feedback for this question.",
            examples=["Good explanation — revise the light-dependent reactions for full marks."],
        ),
    ]

    percentage: Annotated[
        float,
        Field(ge=0.0, le=100.0, description="Score as a percentage.", examples=[80.0]),
    ]

    grade: Annotated[
        GradeLevel,
        Field(description="Letter grade for this question.", examples=["A"]),
    ]

    component_scores: Annotated[
        Optional[ComponentScores],
        Field(
            default=None,
            description="Diagnostic component scores (only present when include_details=true).",
        ),
    ]

    student_answered: Annotated[
        bool,
        Field(
            default=True,
            description="False when the question was missing from the student's answer sheet.",
        ),
    ]


# ═══════════════════════════════════════════════════════════════════════════════
# TOP-LEVEL RESPONSE
# ═══════════════════════════════════════════════════════════════════════════════

class EvaluationResponse(_Base):
    """
    Complete paper evaluation result returned by POST /evaluation/evaluate.

    Example
    -------
    {
        "status":              "success",
        "total_marks":         87.0,
        "max_marks":           100.0,
        "percentage":          87.0,
        "grade":               "A",
        "questions_evaluated": 10,
        "questions_attempted": 9,
        "processing_time_ms":  3420.5,
        "questions": [ … ]
    }
    """

    status: Annotated[str, Field(default="success", examples=["success"])]

    total_marks: Annotated[
        float,
        Field(
            ge=0.0,
            description="Sum of marks awarded across all questions.",
            examples=[87.0],
        ),
    ]

    max_marks: Annotated[
        float,
        Field(ge=0.0, description="Total maximum marks for the paper.", examples=[100.0]),
    ]

    percentage: Annotated[
        float,
        Field(ge=0.0, le=100.0, description="Overall score as a percentage.", examples=[87.0]),
    ]

    grade: Annotated[
        GradeLevel,
        Field(description="Overall letter grade for the paper.", examples=["A"]),
    ]

    questions_evaluated: Annotated[
        int,
        Field(ge=0, description="Total number of questions detected in the answer key."),
    ]

    questions_attempted: Annotated[
        int,
        Field(ge=0, description="Number of questions the student actually answered."),
    ]

    processing_time_ms: Annotated[
        float,
        Field(ge=0.0, description="Total evaluation time in milliseconds."),
    ]

    questions: Annotated[
        list[QuestionResult],
        Field(description="Per-question results sorted by question number."),
    ]
