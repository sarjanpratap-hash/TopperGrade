"""
api/manual_evaluation.py

FastAPI router for teacher manual evaluations.
Prefix: /api/v1/manual-evaluation   Tag: Manual Evaluation

Endpoints
---------
POST  /manual-evaluation                  — create or replace evaluation for a sheet
GET   /manual-evaluation/sheet/{id}       — load existing evaluation (404 if none)
PATCH /manual-evaluation/{eval_id}        — partial update
"""

from __future__ import annotations

import logging
import math
from datetime import date
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from database.config import DBSession
from models.answer_sheet import AnswerSheet
from models.evaluation_job import EvaluationJob
from models.manual_evaluation import ManualEvaluation
from models.user import User, UserRole
from schemas.manual_evaluation import (
    ManualEvaluationListItem,
    ManualEvaluationListResponse,
    ManualEvaluationResponse,
    ManualEvaluationSave,
    ManualEvaluationSaveResponse,
    ManualEvaluationUpdate,
    QuestionItem,
    compute_summary,
)
from services.auth_service import get_current_user
from services.evaluation_sync_service import resolve_exam_for_manual, sync_manual_to_job
from services.student_info_extraction_service import apply_extracted_to_manual
from services.topic_analytics_service import refresh_topic_analytics_for_manual

logger = logging.getLogger("toppergrade.api.manual_evaluation")

router = APIRouter(
    prefix="/manual-evaluation",
    tags=["Manual Evaluation"],
    responses={
        401: {"description": "Authentication required."},
        403: {"description": "Not authorized."},
        404: {"description": "Not found."},
    },
)

CurrentUser = Annotated[User, Depends(get_current_user)]


# ─── Helpers ──────────────────────────────────────────────────────────────────

def _role_str(role) -> str:
    return role.value if hasattr(role, "value") else str(role)


def _is_admin(user: User) -> bool:
    return _role_str(user.role) == UserRole.ADMIN.value


async def _get_sheet_or_403(
    sheet_id: str, user: User, db: AsyncSession
) -> AnswerSheet:
    result = await db.execute(select(AnswerSheet).where(AnswerSheet.id == sheet_id))
    sheet: AnswerSheet | None = result.scalar_one_or_none()
    if sheet is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Answer sheet not found.")
    if not _is_admin(user) and str(sheet.user_id) != str(user.id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to evaluate this sheet.",
        )
    return sheet


def _questions_to_dicts(questions: list[QuestionItem]) -> list[dict]:
    return [
        {
            "number":        q.number,
            "max_marks":     q.max_marks,
            "awarded":       q.awarded,
            "feedback":      q.feedback,
            "teacher_notes": q.teacher_notes,
            "status":        q.status,
        }
        for q in questions
    ]


def _orm_to_response(
    ev: ManualEvaluation,
    *,
    upload_date=None,
    ai_status: Optional[str] = None,
) -> ManualEvaluationResponse:
    raw = ev.questions or []
    questions = [
        QuestionItem(
            number=int(q.get("number", i + 1)),
            max_marks=float(q.get("max_marks", 0)),
            awarded=float(q.get("awarded", 0)),
            feedback=str(q.get("feedback", "")),
            teacher_notes=str(q.get("teacher_notes", "")),
            status=str(q.get("status", "")),
        )
        for i, q in enumerate(raw)
    ]
    eval_date = ev.evaluation_date
    if isinstance(eval_date, str):
        try:
            eval_date = date.fromisoformat(eval_date)
        except Exception:
            eval_date = None

    return ManualEvaluationResponse(
        id=ev.id,
        sheet_id=ev.sheet_id,
        teacher_id=ev.teacher_id,
        student_name=ev.student_name,
        roll_number=ev.roll_number,
        class_name=ev.class_name,
        section=ev.section,
        subject=ev.subject,
        exam_name=ev.exam_name,
        exam_id=ev.exam_id,
        evaluation_job_id=ev.evaluation_job_id,
        upload_date=upload_date,
        ai_status=ai_status,
        teacher_name=ev.teacher_name,
        teacher_email=ev.teacher_email,
        student_email=getattr(ev, "student_email", None),
        evaluation_date=eval_date,
        questions=questions,
        total_awarded=ev.total_awarded,
        total_max=ev.total_max,
        percentage=ev.percentage,
        grade=ev.grade,
        pass_fail=ev.pass_fail,
        status=ev.status,
        notes=ev.notes,
        created_at=ev.created_at,
        updated_at=ev.updated_at,
    )


def _apply_payload(
    ev: ManualEvaluation,
    payload: ManualEvaluationSave | ManualEvaluationUpdate,
    teacher_id: str,
) -> None:
    """
    Write payload fields onto an ORM row.

    Uses `model_fields_set` so only the keys actually present in the request
    body are written.  This supports both full-replace (POST) and partial-update
    (PATCH) semantics from the same helper.

    Empty strings ARE written — they clear a previously stored value.
    Only truly absent keys are skipped.
    """
    ev.teacher_id = teacher_id

    _SCALAR_FIELDS = (
        "student_name", "roll_number", "class_name", "section",
        "subject", "exam_name", "teacher_name", "teacher_email", "student_email",
        "evaluation_date", "notes", "status", "exam_id",
    )
    sent = payload.model_fields_set  # keys present in the request body

    for field in _SCALAR_FIELDS:
        if field in sent:
            setattr(ev, field, getattr(payload, field))

    if "questions" in sent and payload.questions is not None:
        ta, tm, pct, grade, pf = compute_summary(payload.questions)
        ev.questions     = _questions_to_dicts(payload.questions)
        ev.total_awarded = ta
        ev.total_max     = tm
        ev.percentage    = pct
        ev.grade         = grade
        ev.pass_fail     = pf


# ═══════════════════════════════════════════════════════════════════════════════
# POST /manual-evaluation
# ═══════════════════════════════════════════════════════════════════════════════

@router.post(
    "",
    response_model=ManualEvaluationSaveResponse,
    status_code=status.HTTP_200_OK,
    summary="Save (create or replace) a manual evaluation for an answer sheet",
)
async def save_evaluation(
    payload: ManualEvaluationSave,
    db: DBSession,
    current_user: CurrentUser,
) -> ManualEvaluationSaveResponse:
    """Create or fully replace the evaluation for a sheet."""
    sheet = await _get_sheet_or_403(payload.sheet_id, current_user, db)

    result = await db.execute(
        select(ManualEvaluation).where(ManualEvaluation.sheet_id == sheet.id)
    )
    existing: ManualEvaluation | None = result.scalar_one_or_none()

    if existing:
        _apply_payload(existing, payload, str(current_user.id))
        ev  = existing
        msg = "Evaluation updated successfully."
    else:
        ev = ManualEvaluation(sheet_id=sheet.id)
        _apply_payload(ev, payload, str(current_user.id))
        db.add(ev)
        msg = "Evaluation saved successfully."

    if sheet.extracted_student_info:
        apply_extracted_to_manual(ev, sheet.extracted_student_info)
    elif not sheet.extracted_student_info:
        from services.student_info_extraction_service import extract_and_persist_sheet_info  # noqa: PLC0415
        try:
            info = await extract_and_persist_sheet_info(db, sheet)
            if info:
                apply_extracted_to_manual(ev, info)
        except Exception:
            logger.exception("save_evaluation: student extract failed sheet=%s", sheet.id)

    await db.flush()

    if not ev.exam_id and ev.exam_name:
        try:
            await resolve_exam_for_manual(ev, str(current_user.id), db)
        except HTTPException:
            pass

    await db.refresh(ev)

    try:
        await sync_manual_to_job(ev, db)
    except Exception:
        logger.exception("save_evaluation: sync_manual_to_job failed eval=%s", ev.id)
    if ev.questions:
        try:
            await refresh_topic_analytics_for_manual(ev, db)
        except Exception:
            logger.exception("save_evaluation: topic analytics refresh failed eval=%s", ev.id)

    logger.info(
        "save_evaluation: teacher=%s sheet=%s grade=%s pct=%.1f status=%s",
        current_user.id, sheet.id, ev.grade, ev.percentage, ev.status,
    )
    return ManualEvaluationSaveResponse(message=msg, evaluation=_orm_to_response(ev))


# ═══════════════════════════════════════════════════════════════════════════════
# GET /manual-evaluation/list
# ═══════════════════════════════════════════════════════════════════════════════

@router.get(
    "/list",
    response_model=ManualEvaluationListResponse,
    status_code=status.HTTP_200_OK,
    summary="List manual evaluations for AI Evaluation picker",
)
async def list_manual_evaluations(
    db: DBSession,
    current_user: CurrentUser,
    search: Optional[str] = Query(default=None),
    subject: Optional[str] = Query(default=None),
    status_filter: Optional[str] = Query(default=None, alias="status"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
) -> ManualEvaluationListResponse:
    """List saved manual evaluations with sheet upload date and AI job status."""
    stmt = (
        select(ManualEvaluation, AnswerSheet, EvaluationJob)
        .join(AnswerSheet, ManualEvaluation.sheet_id == AnswerSheet.id)
        .outerjoin(EvaluationJob, EvaluationJob.manual_evaluation_id == ManualEvaluation.id)
        .where(AnswerSheet.user_id == str(current_user.id))
        .order_by(ManualEvaluation.updated_at.desc())
    )

    if status_filter:
        stmt = stmt.where(ManualEvaluation.status == status_filter)
    if subject:
        stmt = stmt.where(ManualEvaluation.subject.ilike(f"%{subject}%"))

    rows = list((await db.execute(stmt)).all())

    if search:
        q = search.lower()
        rows = [
            r for r in rows
            if q in (r[0].student_name or "").lower()
            or q in (r[0].roll_number or "").lower()
            or q in (r[0].exam_name or "").lower()
            or q in (r[0].subject or "").lower()
        ]

    total = len(rows)
    pages = max(1, math.ceil(total / page_size))
    start = (page - 1) * page_size
    page_rows = rows[start: start + page_size]

    items: list[ManualEvaluationListItem] = []
    for ev, sheet, job in page_rows:
        items.append(ManualEvaluationListItem(
            id=ev.id,
            sheet_id=ev.sheet_id,
            student_name=ev.student_name,
            roll_number=ev.roll_number,
            exam_name=ev.exam_name,
            subject=ev.subject,
            class_name=ev.class_name,
            upload_date=sheet.created_at,
            status=ev.status,
            evaluation_job_id=ev.evaluation_job_id or (job.id if job else None),
            ai_status=job.status if job else None,
        ))

    return ManualEvaluationListResponse(
        total=total, page=page, page_size=page_size, pages=pages, items=items,
    )


# ═══════════════════════════════════════════════════════════════════════════════
# GET /manual-evaluation/sheet/{sheet_id}
# ═══════════════════════════════════════════════════════════════════════════════

@router.get(
    "/sheet/{sheet_id}",
    response_model=ManualEvaluationResponse,
    status_code=status.HTTP_200_OK,
    summary="Get the manual evaluation for an answer sheet",
    responses={404: {"description": "No evaluation found for this sheet."}},
)
async def get_evaluation_by_sheet(
    sheet_id: str,
    db: DBSession,
    current_user: CurrentUser,
) -> ManualEvaluationResponse:
    await _get_sheet_or_403(sheet_id, current_user, db)

    result = await db.execute(
        select(ManualEvaluation).where(ManualEvaluation.sheet_id == sheet_id)
    )
    ev: ManualEvaluation | None = result.scalar_one_or_none()
    if ev is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No evaluation found for this sheet.",
        )
    return _orm_to_response(ev)


# ═══════════════════════════════════════════════════════════════════════════════
# PATCH /manual-evaluation/{eval_id}
# ═══════════════════════════════════════════════════════════════════════════════

@router.patch(
    "/{eval_id}",
    response_model=ManualEvaluationSaveResponse,
    status_code=status.HTTP_200_OK,
    summary="Partially update an existing manual evaluation",
)
async def update_evaluation(
    eval_id: str,
    payload: ManualEvaluationUpdate,
    db: DBSession,
    current_user: CurrentUser,
) -> ManualEvaluationSaveResponse:
    result = await db.execute(
        select(ManualEvaluation).where(ManualEvaluation.id == eval_id)
    )
    ev: ManualEvaluation | None = result.scalar_one_or_none()
    if ev is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Evaluation not found.")

    await _get_sheet_or_403(ev.sheet_id, current_user, db)
    _apply_payload(ev, payload, str(current_user.id))

    await db.flush()

    if not ev.exam_id and ev.exam_name:
        try:
            await resolve_exam_for_manual(ev, str(current_user.id), db)
        except HTTPException:
            pass

    await db.refresh(ev)

    try:
        await sync_manual_to_job(ev, db)
    except Exception:
        logger.exception("update_evaluation: sync_manual_to_job failed eval=%s", eval_id)
    if ev.questions:
        try:
            await refresh_topic_analytics_for_manual(ev, db)
        except Exception:
            logger.exception("update_evaluation: topic analytics refresh failed eval=%s", eval_id)

    logger.info(
        "update_evaluation: teacher=%s eval=%s grade=%s pct=%.1f",
        current_user.id, eval_id, ev.grade, ev.percentage,
    )
    return ManualEvaluationSaveResponse(
        message="Evaluation updated successfully.",
        evaluation=_orm_to_response(ev),
    )
