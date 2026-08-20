"""
grading/grading_service.py

Semantic AI Grading Engine for TopperGrade.

Architecture
------------
    scoring.py   — deterministic semantic scoring + mark allocation
    feedback.py  — strengths, mistakes, reasoning, summary text
    grading_service.py (this file) — orchestration + API adapter

Public classes
--------------
    SemanticGradingEngine  — primary engine for evaluation pipeline
    GradingService         — async wrapper for POST /api/v1/grading/* (backward compatible)
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from typing import Optional

from grading.feedback import (
    build_feedback_summary,
    build_mistakes,
    build_reasoning,
    build_strengths,
)
from grading.scoring import (
    allocate_marks,
    compute_confidence,
    compute_score_components,
    extract_keywords,
)
from schemas.grading import (
    ComponentScores,
    FeedbackDetail,
    GradeLevel,
    GradeRequest,
    GradingResponse,
    QuestionType,
)

logger = logging.getLogger("toppergrade.grading")


# ─── Engine I/O ───────────────────────────────────────────────────────────────

@dataclass
class GradingEngineInput:
    question:        str = ""
    correct_answer:  str = ""
    student_answer:  str = ""
    maximum_marks:   float = 0.0
    difficulty:      str = "medium"
    keywords:        Optional[list[str]] = None
    ocr_confidence:  float = 55.0


@dataclass
class GradingEngineOutput:
    awarded_marks: float
    percentage:    float
    confidence:    float
    strengths:     list[str] = field(default_factory=list)
    mistakes:      list[str] = field(default_factory=list)
    feedback:      str = ""
    reasoning:     str = ""


_NO_ANSWER = "No answer detected."

_GRADE_THRESHOLDS: list[tuple[float, GradeLevel]] = [
    (90.0, GradeLevel.A_PLUS),
    (80.0, GradeLevel.A),
    (70.0, GradeLevel.B_PLUS),
    (60.0, GradeLevel.B),
    (50.0, GradeLevel.C),
    (40.0, GradeLevel.D),
    (0.0,  GradeLevel.F),
]


def _assign_grade(percentage: float) -> GradeLevel:
    for threshold, grade in _GRADE_THRESHOLDS:
        if percentage >= threshold:
            return grade
    return GradeLevel.F


# ─── Core engine (synchronous) ────────────────────────────────────────────────

class SemanticGradingEngine:
    """
    Deterministic semantic grading engine.

    Same inputs always produce the same marks (rounded to 0.1).
    """

    def grade(self, inp: GradingEngineInput) -> GradingEngineOutput:
        student = (inp.student_answer or "").strip()
        correct = (inp.correct_answer or "").strip()
        max_m = float(inp.maximum_marks or 0)
        difficulty = (inp.difficulty or "medium").lower()

        logger.info(
            "SemanticGradingEngine.grade: q_len=%d student_len=%d max_marks=%.1f diff=%s",
            len(inp.question or ""), len(student), max_m, difficulty,
        )

        if not student:
            return GradingEngineOutput(
                awarded_marks=0.0,
                percentage=0.0,
                confidence=0.0,
                strengths=[],
                mistakes=["No answer was detected for this question."],
                feedback="No answer was detected in the uploaded sheet for this question.",
                reasoning="Empty student response → zero marks.",
            )

        if not correct:
            logger.warning("SemanticGradingEngine: no model answer — awarding conservatively")
            return GradingEngineOutput(
                awarded_marks=0.0,
                percentage=0.0,
                confidence=30.0,
                strengths=["Student provided a response."],
                mistakes=["No model answer on file to compare against."],
                feedback="Cannot grade — no model answer stored for this question.",
                reasoning="Missing correct answer in answer key.",
            )

        kw_list = inp.keywords or extract_keywords(correct)
        components = compute_score_components(student, correct, kw_list)
        awarded, pct = allocate_marks(components, max_m, difficulty)
        confidence = compute_confidence(components, inp.ocr_confidence)

        strengths = build_strengths(components)
        mistakes = build_mistakes(components, correct)
        reasoning = build_reasoning(components, awarded, max_m, difficulty)
        feedback = build_feedback_summary(strengths, mistakes, reasoning, awarded, max_m)

        logger.info(
            "SemanticGradingEngine.grade: awarded=%.1f/%.1f pct=%.1f conf=%.1f sem=%.2f",
            awarded, max_m, pct, confidence, components.semantic_similarity,
        )

        return GradingEngineOutput(
            awarded_marks=awarded,
            percentage=pct,
            confidence=confidence,
            strengths=strengths,
            mistakes=mistakes,
            feedback=feedback,
            reasoning=reasoning,
        )


def _engine_output_to_api_response(
    out: GradingEngineOutput,
    max_marks: float,
    q_type: QuestionType,
) -> GradingResponse:
    """Map engine output to legacy GradingResponse for /api/v1/grading."""
    grade = _assign_grade(out.percentage)

    weaknesses = out.mistakes or ["Minor inaccuracies noted."]
    suggestions = (
        ["Review the model answer and include missing key terms."]
        if out.mistakes else
        ["Well done — continue practising similar questions."]
    )

    return GradingResponse(
        marks=out.awarded_marks,
        max_marks=max_marks,
        percentage=out.percentage,
        grade=grade,
        confidence=round(out.confidence / 100, 4),
        feedback=FeedbackDetail(
            strengths=out.strengths or ["Attempted the question."],
            weaknesses=weaknesses,
            suggestions=suggestions,
            teacher_comment=out.feedback.split("\n")[0] if out.feedback else "",
        ),
        component_scores=ComponentScores(
            semantic_similarity=0.0,
            keyword_coverage=0.0,
            grammar_score=0.0,
            relevance_score=0.0,
        ),
    )


def _compute_scores_sync(request: GradeRequest) -> GradingResponse:
    """Backward-compatible sync entry used by GradingService.grade()."""
    engine = SemanticGradingEngine()
    out = engine.grade(GradingEngineInput(
        question=request.question_text or "",
        correct_answer=request.official_answer,
        student_answer=request.student_answer,
        maximum_marks=request.max_marks,
        difficulty="medium",
    ))
    return _engine_output_to_api_response(out, request.max_marks, request.question_type)


# ─── Async API service (unchanged interface) ──────────────────────────────────

class GradingService:
    """
    Async wrapper for POST /api/v1/grading/grade-answer.
    Delegates to SemanticGradingEngine via asyncio.to_thread().
    """

    async def grade(self, request: GradeRequest) -> GradingResponse:
        logger.info(
            "GradingService.grade: q_type=%s max_marks=%s student_len=%d",
            request.question_type.value,
            request.max_marks,
            len(request.student_answer),
        )
        result = await asyncio.to_thread(_compute_scores_sync, request)
        logger.info(
            "GradingService.grade: marks=%s/%s grade=%s",
            result.marks, result.max_marks, result.grade.value,
        )
        return result
