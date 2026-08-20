"""
services/exam_readiness_service.py

Validates that an exam has complete context before AI student evaluation.
"""

from __future__ import annotations

from typing import Any

from fastapi import HTTPException, status

from models.exam import Exam, ExamQuestion

# Student answer → question mapping below this → needs teacher review (80%).
STUDENT_MAPPING_CONFIDENCE_MIN = 0.80
PER_QUESTION_MAPPING_MIN = 0.80


def effective_question_text(question: ExamQuestion | Any) -> str:
    """Resolved question stem used for grading (backward compatible with notes)."""
    qt = (getattr(question, "question_text", None) or "").strip()
    if qt:
        return qt
    notes = (getattr(question, "notes", None) or "").strip()
    if notes:
        return notes
    num = getattr(question, "question_number", None)
    return f"Question {num}" if num else ""


def validate_exam_ready_for_evaluation(
    exam: Exam,
    *,
    require_finalized: bool = True,
) -> list[str]:
    """
    Return human-readable validation errors.

    Rules:
    - Every question must have question text and expected answer.
    - Exam must be finalized (status or pipeline_stage == ready) when require_finalized.
    """
    errors: list[str] = []

    if not exam.questions:
        errors.append("Exam has no questions configured.")
        return errors

    if require_finalized and exam.status != "ready" and exam.pipeline_stage != "ready":
        errors.append(
            "Exam is not finalized. Complete question paper + answer key review "
            "and set status to 'Ready for AI' before evaluating student sheets."
        )

    for q in sorted(exam.questions, key=lambda x: x.question_number):
        qt_raw = (getattr(q, "question_text", None) or "").strip()
        notes = (q.notes or "").strip()
        if not qt_raw and not notes:
            errors.append(
                f"Q{q.question_number}: missing question text "
                f"(upload question paper or enter manually)."
            )

        ca = (q.correct_answer or "").strip()
        if not ca:
            errors.append(
                f"Q{q.question_number}: missing expected answer "
                f"(upload answer key and run OCR, or enter manually)."
            )
        if float(q.max_marks or 0) <= 0:
            errors.append(f"Q{q.question_number}: max marks must be greater than 0.")

    return errors


def assert_exam_ready_for_evaluation(exam: Exam, *, require_finalized: bool = True) -> None:
    errors = validate_exam_ready_for_evaluation(exam, require_finalized=require_finalized)
    if errors:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"message": "Exam is not ready for AI evaluation.", "errors": errors},
        )


def should_flag_student_mapping_review(
    global_mapping_confidence: float,
    unanswered_ratio: float,
    sequential_fallback: bool,
) -> bool:
    """True when student answer segmentation is too uncertain to trust marks."""
    if global_mapping_confidence < STUDENT_MAPPING_CONFIDENCE_MIN:
        return True
    if sequential_fallback and global_mapping_confidence < 0.85:
        return True
    if unanswered_ratio > 0.5:
        return True
    return False
