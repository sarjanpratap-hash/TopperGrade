"""
services/evaluation_pipeline_service.py

Orchestrates the full AI evaluation pipeline for one EvaluationJob:

    Student PDF → OCR → Answer Segmentation → AI grading → Result persistence
"""

from __future__ import annotations

import logging
import time
import traceback
from pathlib import Path
from typing import Any, Optional

from models.evaluation_job import EvaluationJob
from models.exam import Exam
from services.ai_grading_service import grade_exam_questions
from services.answer_segmentation_service import (
    segment_answers,
    segments_to_answer_map,
    segments_to_dicts,
)
from services.evaluation_result_service import (
    apply_results_to_job,
    build_run_summary,
    compute_aggregate,
)
from services.exam_readiness_service import (
    assert_exam_ready_for_evaluation,
    should_flag_student_mapping_review,
)
from services.student_ocr_service import extract_student_ocr_bundle

logger = logging.getLogger("toppergrade.services.evaluation_pipeline")


class EvaluationPipelineError(Exception):
    """Raised when a pipeline stage fails irrecoverably."""


async def run_evaluation_pipeline(
    job: EvaluationJob,
    exam: Exam,
    pdf_path: Path,
    *,
    grading_questions: Optional[list] = None,
) -> dict[str, Any]:
    """
    Execute OCR → segmentation → grading for one job.

    Does not commit to the database; caller manages session + status transitions.
    """
    if not exam.questions:
        raise EvaluationPipelineError(
            "This exam has no answer-key questions. "
            "Add questions on the Exam page before running AI evaluation."
        )

    if not pdf_path.is_file():
        raise EvaluationPipelineError(
            f"Uploaded answer sheet not found: {pdf_path}"
        )

    assert_exam_ready_for_evaluation(exam, require_finalized=True)

    logger.info(
        "run_evaluation_pipeline: START job=%s exam=%s pdf=%s questions=%d",
        job.id, exam.id, pdf_path.name, len(exam.questions),
    )

    # ── Stage 1: OCR ──────────────────────────────────────────────────────────
    try:
        t_ocr = time.perf_counter()
        logger.info(
            "run_evaluation_pipeline: OCR started job=%s status=ocr_processing",
            job.id,
        )
        ocr_bundle = await extract_student_ocr_bundle(pdf_path, evaluation_id=job.id)
        logger.info(
            "run_evaluation_pipeline: OCR finished job=%s elapsed=%.2fs",
            job.id, time.perf_counter() - t_ocr,
        )
    except TimeoutError as exc:
        logger.error(
            "run_evaluation_pipeline: OCR TIMEOUT job=%s", job.id,
        )
        raise EvaluationPipelineError("OCR Timeout") from exc
    except Exception as exc:
        logger.exception(
            "run_evaluation_pipeline: OCR stage failed job=%s", job.id,
        )
        raise EvaluationPipelineError(
            f"OCR extraction failed: {exc}\n{traceback.format_exc()[-2000:]}"
        ) from exc

    ocr_text = ocr_bundle.get("full_text") or ""
    ocr_confidence = float(ocr_bundle.get("ocr_confidence") or 0)
    raw_lines = ocr_bundle.get("raw_lines") or []

    logger.info(
        "run_evaluation_pipeline: OCR job=%s chars=%d lines=%d confidence=%.1f",
        job.id, len(ocr_text), len(raw_lines), ocr_confidence,
    )

    if not ocr_text.strip():
        logger.warning("run_evaluation_pipeline: empty OCR for job=%s", job.id)

    # ── Stage 2: Answer segmentation ──────────────────────────────────────────
    try:
        segmentation = segment_answers(ocr_text, exam.questions, raw_lines=raw_lines)
    except Exception as exc:
        logger.exception(
            "run_evaluation_pipeline: segmentation failed job=%s", job.id,
        )
        raise EvaluationPipelineError(
            f"Answer segmentation failed: {exc}\n{traceback.format_exc()[-2000:]}"
        ) from exc

    segmented_dicts = segments_to_dicts(segmentation.segments)
    sorted_qs = sorted(exam.questions, key=lambda q: q.question_number)
    q_numbers = [q.question_number for q in sorted_qs]
    student_answers = segments_to_answer_map(segmentation.segments, q_numbers)
    mapping_by_q = {
        s.question_number: float(s.confidence)
        for s in segmentation.segments
    }
    for num in q_numbers:
        if num not in mapping_by_q:
            mapping_by_q[num] = 0.0

    unanswered_ratio = (
        len(segmentation.unanswered) / len(q_numbers) if q_numbers else 1.0
    )
    flag_mapping_review = should_flag_student_mapping_review(
        segmentation.mapping_confidence,
        unanswered_ratio,
        segmentation.sequential_fallback,
    )

    logger.info(
        "run_evaluation_pipeline: SEGMENTATION job=%s detected=%d mapping_conf=%.2f "
        "unanswered=%s sequential=%s",
        job.id,
        len(segmentation.segments),
        segmentation.mapping_confidence,
        segmentation.unanswered,
        segmentation.sequential_fallback,
    )

    # ── Stage 3: AI grading ─────────────────────────────────────────────────
    try:
        qs_for_grading = grading_questions if grading_questions is not None else exam.questions
        question_results = await grade_exam_questions(
            qs_for_grading,
            student_answers,
            ocr_confidence,
            mapping_confidence_by_q=mapping_by_q,
        )

        if flag_mapping_review:
            for r in question_results:
                if not r.get("needs_teacher_review"):
                    r["needs_teacher_review"] = True
                    r["awarded_marks"] = 0.0
                    r["feedback"] = (
                        "Needs teacher review — overall answer mapping confidence "
                        f"too low ({segmentation.mapping_confidence:.0%})."
                    )
                    r["mistakes"] = r.get("mistakes") or []
                    r["mistakes"].append("Low-confidence answer segmentation")
    except Exception as exc:
        logger.exception(
            "run_evaluation_pipeline: grading failed job=%s", job.id,
        )
        raise EvaluationPipelineError(
            f"AI grading failed: {exc}\n{traceback.format_exc()[-2000:]}"
        ) from exc

    # ── Stage 4: Aggregate results ────────────────────────────────────────────
    aggregate = compute_aggregate(question_results)
    summary = build_run_summary(question_results, aggregate)

    logger.info(
        "run_evaluation_pipeline: DONE job=%s score=%.1f/%.1f grade=%s",
        job.id,
        aggregate["total_marks"],
        aggregate["max_marks"],
        aggregate["grade"],
    )

    return {
        "ocr_text":            ocr_text,
        "ocr_confidence":      ocr_confidence,
        "raw_lines":           raw_lines,
        "segmented_answers":   segmented_dicts,
        "mapping_audit":       segmentation.mapping_audit,
        "segmentation":        segmentation,
        "student_answers":     student_answers,
        "question_results":    question_results,
        "aggregate":           aggregate,
        "summary_message":     summary,
        "needs_teacher_review": flag_mapping_review or any(
            r.get("needs_teacher_review") for r in question_results
        ),
    }


async def rerun_grading_with_mappings(
    job: EvaluationJob,
    exam: Exam,
    *,
    student_answers: dict[int, str],
    mapping_by_q: dict[int, float],
    ocr_confidence: float,
    segmented_answers: list[dict[str, Any]],
    mapping_audit: Optional[dict[str, Any]],
) -> dict[str, Any]:
    """Re-run AI grading after teacher confirms or adjusts answer mappings."""
    question_results = await grade_exam_questions(
        exam.questions,
        student_answers,
        ocr_confidence,
        mapping_confidence_by_q=mapping_by_q,
    )
    aggregate = compute_aggregate(question_results)
    summary = build_run_summary(question_results, aggregate)
    needs_review = any(r.get("needs_teacher_review") for r in question_results)
    return {
        "question_results": question_results,
        "aggregate": aggregate,
        "summary_message": summary,
        "needs_teacher_review": needs_review,
        "segmented_answers": segmented_answers,
        "mapping_audit": mapping_audit,
    }


def persist_pipeline_results(
    job: EvaluationJob,
    pipeline_output: dict[str, Any],
    *,
    status: str = "ready_for_review",
) -> dict[str, Any]:
    final_status = status
    if pipeline_output.get("needs_teacher_review"):
        final_status = "needs_teacher_review"

    return apply_results_to_job(
        job,
        extracted_text=pipeline_output.get("ocr_text") or None,
        raw_ocr_text=pipeline_output.get("ocr_text") or None,
        segmented_answers=pipeline_output.get("segmented_answers"),
        mapping_audit=pipeline_output.get("mapping_audit"),
        question_results=pipeline_output["question_results"],
        status=final_status,
        error_message=None,
    )
