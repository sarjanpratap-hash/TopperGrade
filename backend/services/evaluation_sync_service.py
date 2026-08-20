"""
services/evaluation_sync_service.py

Synchronises Manual Evaluation (source of truth) with AI Evaluation jobs.

Manual evaluation owns: student metadata, question marks, manual edits, PDF (via sheet).
Exam owns: correct answers, keywords, difficulty, rubric/teacher_notes on questions.
AI evaluation owns: OCR, segmentation, grading, feedback — updates the linked records.
"""

from __future__ import annotations

import json
import logging
import uuid
from dataclasses import dataclass
from typing import Any, Optional

import sqlalchemy as sa
from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from core.paths import resolve_stored_file_path
from models.answer_sheet import AnswerSheet
from models.evaluation_job import EvaluationJob
from models.exam import Exam
from models.manual_evaluation import ManualEvaluation

logger = logging.getLogger("toppergrade.services.evaluation_sync")


@dataclass
class GradingQuestionContext:
    """Merged exam + manual question row used for AI grading only."""
    question_number: int
    question_text:   str
    correct_answer:  str
    max_marks:       float
    keywords:        Optional[str] = None
    difficulty:      str = "medium"
    teacher_notes:   Optional[str] = None
    notes:           Optional[str] = None


async def resolve_exam_for_manual(
    manual: ManualEvaluation,
    teacher_id: str,
    db: AsyncSession,
) -> Exam:
    """Find the exam linked to a manual evaluation (by id or name)."""
    if manual.exam_id:
        result = await db.execute(
            sa.select(Exam).where(
                Exam.id == manual.exam_id,
                Exam.teacher_id == teacher_id,
            )
        )
        exam = result.scalar_one_or_none()
        if exam:
            await db.refresh(exam, attribute_names=["questions"])
            return exam

    if manual.exam_name:
        result = await db.execute(
            sa.select(Exam)
            .where(
                Exam.teacher_id == teacher_id,
                Exam.exam_name == manual.exam_name,
            )
            .order_by(Exam.updated_at.desc())
        )
        exam = result.scalars().first()
        if exam:
            manual.exam_id = exam.id
            await db.refresh(exam, attribute_names=["questions"])
            return exam

    raise HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        detail=(
            "No exam linked to this manual evaluation. "
            "Set exam_name to match an existing exam, or link exam_id."
        ),
    )


def build_grading_questions(
    exam: Exam,
    manual: Optional[ManualEvaluation] = None,
) -> list[GradingQuestionContext]:
    """
    Merge exam answer-key metadata with manual-evaluation question edits.

    Manual evaluation max_marks and teacher_notes override exam defaults.
    Correct answers and keywords always come from the exam answer key.
    """
    manual_map: dict[int, dict[str, Any]] = {}
    if manual and manual.questions:
        for q in manual.questions:
            num = int(q.get("number") or q.get("question_number") or 0)
            if num:
                manual_map[num] = q

    merged: list[GradingQuestionContext] = []
    for eq in sorted(exam.questions, key=lambda q: q.question_number):
        mq = manual_map.get(eq.question_number, {})
        max_m = float(mq.get("max_marks") if mq.get("max_marks") is not None else eq.max_marks)
        manual_notes = (mq.get("teacher_notes") or "").strip()
        exam_notes = (eq.teacher_notes or eq.notes or "").strip()
        rubric = manual_notes or exam_notes or None

        merged.append(GradingQuestionContext(
            question_number=eq.question_number,
            question_text=(
                getattr(eq, "question_text", None)
                or (eq.notes or "").strip()
                or f"Question {eq.question_number}"
            ),
            correct_answer=eq.correct_answer or "",
            max_marks=max_m,
            keywords=eq.keywords,
            difficulty=eq.difficulty or "medium",
            teacher_notes=rubric,
            notes=eq.notes,
        ))

    logger.info(
        "build_grading_questions: exam=%s manual=%s questions=%d",
        exam.id, manual.id if manual else None, len(merged),
    )
    return merged


async def get_or_create_ai_job_from_manual(
    manual_eval_id: str,
    teacher_id: str,
    db: AsyncSession,
) -> tuple[EvaluationJob, Exam, ManualEvaluation]:
    """
    Return an AI evaluation job linked to a manual evaluation.

    Reuses existing job when present. References the same answer-sheet PDF
    (no duplicate file copy).
    """
    result = await db.execute(
        sa.select(ManualEvaluation).where(ManualEvaluation.id == manual_eval_id)
    )
    manual: ManualEvaluation | None = result.scalar_one_or_none()
    if not manual:
        raise HTTPException(status_code=404, detail="Manual evaluation not found.")

    sheet_result = await db.execute(
        sa.select(AnswerSheet).where(AnswerSheet.id == manual.sheet_id)
    )
    sheet: AnswerSheet | None = sheet_result.scalar_one_or_none()
    if not sheet:
        raise HTTPException(status_code=404, detail="Answer sheet not found.")

    if str(sheet.user_id) != str(teacher_id):
        raise HTTPException(status_code=403, detail="Access denied.")

    exam = await resolve_exam_for_manual(manual, teacher_id, db)

    if not exam.questions:
        raise HTTPException(
            status_code=422,
            detail="Linked exam has no answer-key questions. Configure the exam first.",
        )

    from services.exam_readiness_service import assert_exam_ready_for_evaluation  # noqa: PLC0415
    assert_exam_ready_for_evaluation(exam, require_finalized=True)

    # Reuse existing linked job
    if manual.evaluation_job_id:
        job_result = await db.execute(
            sa.select(EvaluationJob).where(EvaluationJob.id == manual.evaluation_job_id)
        )
        job = job_result.scalar_one_or_none()
        if job and str(job.teacher_id) == teacher_id:
            _apply_manual_metadata_to_job(job, manual, sheet)
            logger.info("get_or_create_ai_job: reused job=%s manual=%s", job.id, manual.id)
            return job, exam, manual

    # Also check reverse link on evaluation_jobs
    existing = await db.execute(
        sa.select(EvaluationJob).where(
            EvaluationJob.manual_evaluation_id == manual.id,
        )
    )
    job = existing.scalar_one_or_none()
    if job:
        manual.evaluation_job_id = job.id
        _apply_manual_metadata_to_job(job, manual, sheet)
        return job, exam, manual

    job_id = str(uuid.uuid4())
    job = EvaluationJob(
        id=job_id,
        teacher_id=teacher_id,
        exam_id=exam.id,
        manual_evaluation_id=manual.id,
        sheet_id=manual.sheet_id,
        uploaded_pdf=sheet.file_path.replace("\\", "/"),
        original_filename=sheet.original_filename,
        status="uploaded",
    )
    _apply_manual_metadata_to_job(job, manual, sheet)
    db.add(job)
    manual.evaluation_job_id = job.id
    if not manual.exam_id:
        manual.exam_id = exam.id

    await db.flush()
    logger.info(
        "get_or_create_ai_job: created job=%s manual=%s sheet=%s pdf=%r",
        job.id, manual.id, sheet.id, job.uploaded_pdf,
    )
    return job, exam, manual


def _apply_manual_metadata_to_job(
    job: EvaluationJob,
    manual: ManualEvaluation,
    sheet: AnswerSheet,
) -> None:
    """Copy manual-evaluation metadata onto the AI job (source of truth)."""
    job.manual_evaluation_id = manual.id
    job.sheet_id = manual.sheet_id
    job.uploaded_pdf = sheet.file_path.replace("\\", "/")
    job.original_filename = sheet.original_filename
    job.student_name = manual.student_name
    job.student_roll = manual.roll_number
    job.student_class = manual.class_name
    job.student_section = manual.section
    if hasattr(job, "subject"):
        job.subject = manual.subject


async def sync_manual_to_job(
    manual: ManualEvaluation,
    db: AsyncSession,
) -> None:
    """Push manual-evaluation edits to the linked AI job (bidirectional sync)."""
    job: EvaluationJob | None = None
    if manual.evaluation_job_id:
        result = await db.execute(
            sa.select(EvaluationJob).where(EvaluationJob.id == manual.evaluation_job_id)
        )
        job = result.scalar_one_or_none()

    if not job:
        result = await db.execute(
            sa.select(EvaluationJob).where(
                EvaluationJob.manual_evaluation_id == manual.id,
            )
        )
        job = result.scalar_one_or_none()
        if job:
            manual.evaluation_job_id = job.id

    if not job:
        return

    sheet_result = await db.execute(
        sa.select(AnswerSheet).where(AnswerSheet.id == manual.sheet_id)
    )
    sheet = sheet_result.scalar_one_or_none()
    if sheet:
        _apply_manual_metadata_to_job(job, manual, sheet)

    if manual.questions:
        from services.evaluation_result_service import apply_results_to_job  # noqa: PLC0415

        question_rows = []
        for q in manual.questions:
            num = int(q.get("number") or q.get("question_number") or 0)
            if not num:
                continue
            question_rows.append({
                "question_number": num,
                "awarded_marks": float(q.get("awarded") or 0),
                "max_marks": float(q.get("max_marks") or 0),
                "feedback": q.get("feedback") or "",
                "student_answer": q.get("student_answer") or "",
                "correct_answer": q.get("correct_answer") or "",
            })
        if question_rows:
            apply_results_to_job(
                job,
                extracted_text=job.extracted_text,
                question_results=question_rows,
                status=job.status or "ready_for_review",
            )
    elif manual.total_max is not None:
        job.total_marks = float(manual.total_awarded or 0)
        job.max_marks = float(manual.total_max or 0)
        job.percentage = float(manual.percentage or 0)
        job.grade = manual.grade
        job.pass_fail = manual.pass_fail

    await db.flush()
    logger.info(
        "sync_manual_to_job: manual=%s job=%s student=%r",
        manual.id, job.id, manual.student_name,
    )


def resolve_job_pdf_path(job: EvaluationJob) -> Any:
    """
    Resolve PDF path for an evaluation job.

    Uses the linked answer-sheet path when sheet_id is set (shared PDF).
    """

    stored = (job.uploaded_pdf or "").replace("\\", "/")
    disk_path = resolve_stored_file_path(stored)

    if not disk_path.is_file() and stored and not stored.startswith("uploads/"):
        migrated = f"uploads/{stored.lstrip('/')}"
        candidate = resolve_stored_file_path(migrated)
        if candidate.is_file():
            job.uploaded_pdf = migrated
            disk_path = candidate

    return disk_path


async def sync_ai_results_to_manual(
    job: EvaluationJob,
    db: AsyncSession,
) -> None:
    """
    Push AI grading results back to the linked manual evaluation (no duplicate record).
    """
    if not job.manual_evaluation_id:
        return

    result = await db.execute(
        sa.select(ManualEvaluation).where(ManualEvaluation.id == job.manual_evaluation_id)
    )
    manual: ManualEvaluation | None = result.scalar_one_or_none()
    if not manual:
        return

    if job.student_name:
        manual.student_name = job.student_name
    if job.student_roll:
        manual.roll_number = job.student_roll
    if job.student_class:
        manual.class_name = job.student_class
    if job.student_section is not None:
        manual.section = job.student_section

    if not job.question_results:
        await db.flush()
        return

    try:
        ai_results = json.loads(job.question_results)
    except (json.JSONDecodeError, TypeError):
        return

    ai_by_num = {int(r.get("question_number")): r for r in ai_results if r.get("question_number")}

    existing_questions = list(manual.questions or [])
    if not existing_questions and ai_results:
        existing_questions = [
            {
                "number": int(r["question_number"]),
                "max_marks": float(r.get("max_marks") or 0),
                "awarded": 0,
                "feedback": "",
                "teacher_notes": "",
                "status": "",
            }
            for r in ai_results
        ]

    updated: list[dict] = []
    for q in existing_questions:
        num = int(q.get("number") or q.get("question_number") or 0)
        ai = ai_by_num.get(num, {})
        awarded = float(ai.get("awarded_marks") if ai else q.get("awarded") or 0)
        max_m = float(ai.get("max_marks") if ai else q.get("max_marks") or 0)
        feedback = str(ai.get("feedback") or q.get("feedback") or "")
        status_label = q.get("status") or ""
        if not status_label and max_m > 0:
            if awarded >= max_m:
                status_label = "correct"
            elif awarded <= 0:
                status_label = "incorrect"
            else:
                status_label = "partial"

        updated.append({
            "number":        num,
            "max_marks":     max_m,
            "awarded":       awarded,
            "feedback":      feedback,
            "teacher_notes": q.get("teacher_notes") or "",
            "status":        status_label,
            "correct_answer": ai.get("correct_answer") or q.get("correct_answer") or "",
            "student_answer": ai.get("student_answer") or q.get("student_answer") or "",
        })

    manual.questions = updated
    manual.total_awarded = float(job.total_marks or 0)
    manual.total_max = float(job.max_marks or 0)
    manual.percentage = float(job.percentage or 0)
    manual.grade = job.grade or manual.grade
    manual.pass_fail = job.pass_fail or manual.pass_fail
    if manual.status == "draft":
        manual.status = "saved"

    logger.info(
        "sync_ai_results_to_manual: manual=%s job=%s score=%.1f/%.1f",
        manual.id, job.id, manual.total_awarded, manual.total_max,
    )

    await db.flush()
    try:
        from services.topic_analytics_service import refresh_topic_analytics_for_manual  # noqa: PLC0415
        await refresh_topic_analytics_for_manual(manual, db)
    except Exception:
        logger.exception(
            "sync_ai_results_to_manual: topic analytics refresh failed manual=%s",
            manual.id,
        )
