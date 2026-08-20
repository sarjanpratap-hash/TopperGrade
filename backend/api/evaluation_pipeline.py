"""
backend/api/evaluation_pipeline.py

AI Evaluation Pipeline — FastAPI router.

Prefix : /api/v1/evaluations
Tag    : Evaluation Pipeline

Endpoints
---------
POST   /evaluations                      Upload student sheet(s) and link to an exam
GET    /evaluations                      List jobs (paginated, filterable)
GET    /evaluations/export               Batch Excel export (all or filtered by exam)
GET    /evaluations/{job_id}             Single job detail
PUT    /evaluations/{job_id}             Edit student info / question results
POST   /evaluations/{job_id}/run         Run mock AI evaluation
GET    /evaluations/{job_id}/pdf         Stream the uploaded student PDF
GET    /evaluations/{job_id}/export      Excel for a single evaluation job
DELETE /evaluations/{job_id}             Delete job + file

Mock AI evaluation
------------------
The /run endpoint runs the real evaluation pipeline:
  OCR → question mapping → AI grading → result persistence.
"""

from __future__ import annotations

import asyncio
import io
import json
import logging
import math
import mimetypes
import os
import time
import traceback
import uuid
from datetime import datetime
from pathlib import Path
from typing import Annotated, List, Optional

import sqlalchemy as sa
from fastapi import (
    APIRouter, Depends, File, Form, HTTPException, Query,
    UploadFile, status,
)
from fastapi.responses import FileResponse, StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from core.grading import letter_grade, pass_fail_label
from core.paths import get_upload_root, resolve_stored_file_path
from database.config import AsyncSessionLocal
from models.answer_sheet import AnswerSheet
from models.evaluation_job import EvaluationJob
from models.exam import Exam
from models.user import User, UserRole
from schemas.evaluation_job import (
    EvalJobListItem, EvalJobListResponse, EvalJobResponse,
    EvalJobUpdate, EvalQuestionResult, EvalRunResponse,
    MappingResponse, MappingUpdateRequest,
    AnswerBlockItem, QuestionMappingItem,
)
from services.auth_service import get_current_user
from services.evaluation_result_service import (
    apply_results_to_job,
    parse_extracted_payload,
)
from services.evaluation_pipeline_service import (
    EvaluationPipelineError,
    persist_pipeline_results,
    rerun_grading_with_mappings,
    run_evaluation_pipeline,
)
from services.question_mapping_engine import (
    apply_manual_mappings,
    run_question_mapping_engine,
    mapping_audit_payload,
)
from services.evaluation_sync_service import (
    build_grading_questions,
    get_or_create_ai_job_from_manual,
    resolve_job_pdf_path,
    sync_ai_results_to_manual,
)
from services.student_info_extraction_service import (
    apply_extracted_to_job,
    apply_extracted_to_manual,
    extract_and_persist_sheet_info,
    extract_student_info_from_file,
    format_student_display_label,
)
from models.manual_evaluation import ManualEvaluation

logger = logging.getLogger("toppergrade.api.evaluation_pipeline")

# ─── Router ───────────────────────────────────────────────────────────────────

router = APIRouter(
    prefix="/evaluations",
    tags=["Evaluation Pipeline"],
    responses={401: {"description": "Authentication required."}},
)

# ─── Type aliases ─────────────────────────────────────────────────────────────

CurrentUser = Annotated[User, Depends(get_current_user)]

async def _get_db():
    async with AsyncSessionLocal() as db:
        yield db

DB = Annotated[AsyncSession, Depends(_get_db)]

# ─── OCR pipeline status guards ───────────────────────────────────────────────

_PROCESSING_STATUSES = frozenset({"ocr_processing", "ocr_complete", "ai_evaluating"})
_OCR_PIPELINE_TIMEOUT_SEC = int(os.getenv("OCR_PIPELINE_TIMEOUT_SEC", "300"))


def _format_failure_message(reason: str, exc: Optional[BaseException] = None) -> str:
    """Build error_message with optional stack trace (truncated for DB)."""
    if exc is None:
        return reason[:8000]
    stack = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
    combined = f"{reason}\n\n{stack}"
    return combined[:8000]


async def _fail_job_with_fresh_session(
    job_id: str,
    reason: str,
    *,
    exc: Optional[BaseException] = None,
) -> bool:
    """
    Persist status=failed using a new DB session.

    Used when the request session may be invalid (timeout, cancel, crash path).
    Returns True if the job was moved to failed.
    """
    error_message = _format_failure_message(reason, exc)
    try:
        async with AsyncSessionLocal() as fail_db:
            result = await fail_db.execute(
                sa.select(EvaluationJob).where(EvaluationJob.id == job_id)
            )
            job = result.scalar_one_or_none()
            if not job or job.status not in _PROCESSING_STATUSES:
                return False
            job.status = "failed"
            job.error_message = error_message
            job.updated_at = datetime.utcnow()
            await fail_db.commit()
            logger.error(
                "fail_job_with_fresh_session: job=%s final_status=failed reason=%r",
                job_id, reason[:300],
            )
            return True
    except Exception:
        logger.exception(
            "fail_job_with_fresh_session: could not persist failure job=%s", job_id,
        )
        return False


async def _recover_stale_processing_job(job: EvaluationJob, db: AsyncSession) -> None:
    """Mark jobs stuck in a processing state longer than the OCR timeout as failed."""
    if job.status not in _PROCESSING_STATUSES:
        return
    anchor = job.updated_at or job.created_at
    if not anchor:
        return
    age_sec = (datetime.utcnow() - anchor).total_seconds()
    if age_sec <= _OCR_PIPELINE_TIMEOUT_SEC:
        return
    job.status = "failed"
    job.error_message = "OCR Timeout"
    job.updated_at = datetime.utcnow()
    await db.flush()
    logger.warning(
        "recover_stale_processing_job: job=%s was=%s age_sec=%.0f → failed",
        job.id, "processing", age_sec,
    )


async def _ensure_not_stuck_processing(job_id: str) -> None:
    """Safety net: never leave ocr_processing / ai_evaluating after /run exits."""
    await _fail_job_with_fresh_session(
        job_id,
        "Pipeline exited without reaching a terminal status",
    )

# ─── Helpers ──────────────────────────────────────────────────────────────────

def _require_teacher(user: User) -> None:
    role = user.role.value if hasattr(user.role, "value") else str(user.role)
    if role not in (UserRole.TEACHER.value, UserRole.ADMIN.value):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only teachers may access the evaluation pipeline.",
        )


async def _get_job(job_id: str, teacher_id: str, db: AsyncSession) -> EvaluationJob:
    result = await db.execute(
        sa.select(EvaluationJob).where(EvaluationJob.id == job_id)
    )
    job: EvaluationJob | None = result.scalar_one_or_none()
    if not job:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Evaluation job not found.")
    if str(job.teacher_id) != str(teacher_id):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied.")
    return job


async def _get_exam_with_questions(exam_id: str, db: AsyncSession) -> Exam:
    result = await db.execute(
        sa.select(Exam).where(Exam.id == exam_id)
    )
    exam: Exam | None = result.scalar_one_or_none()
    if not exam:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam not found.")
    await db.refresh(exam, attribute_names=["questions"])
    return exam


def _job_display_name(job: EvaluationJob) -> str:
    label = format_student_display_label(job.student_name, job.student_roll)
    if label != "Unknown Student" or (job.student_roll or "").strip():
        return label
    return job.original_filename or label


def _job_to_response(job: EvaluationJob, exam_name: str | None = None) -> EvalJobResponse:
    qr: list[EvalQuestionResult] | None = None
    if job.question_results:
        try:
            raw = json.loads(job.question_results)
            qr  = [EvalQuestionResult(**q) for q in raw]
        except Exception:
            qr = None
    return EvalJobResponse(
        id=job.id,
        teacher_id=job.teacher_id,
        exam_id=job.exam_id,
        exam_name=exam_name,
        student_name=job.student_name,
        student_roll=job.student_roll,
        student_class=job.student_class,
        student_section=job.student_section,
        original_filename=job.original_filename,
        display_name=_job_display_name(job),
        total_marks=job.total_marks,
        max_marks=job.max_marks,
        percentage=job.percentage,
        grade=job.grade,
        pass_fail=job.pass_fail,
        status=job.status,
        error_message=job.error_message,
        question_results=qr,
        manual_evaluation_id=job.manual_evaluation_id,
        sheet_id=job.sheet_id,
        subject=getattr(job, "subject", None),
        created_at=job.created_at,
        updated_at=job.updated_at,
    )


def _job_to_list_item(job: EvaluationJob, exam_name: str | None = None) -> EvalJobListItem:
    return EvalJobListItem(
        id=job.id,
        exam_id=job.exam_id,
        exam_name=exam_name,
        student_name=job.student_name,
        student_roll=job.student_roll,
        original_filename=job.original_filename,
        display_name=_job_display_name(job),
        total_marks=job.total_marks,
        max_marks=job.max_marks,
        percentage=job.percentage,
        grade=job.grade,
        pass_fail=job.pass_fail,
        status=job.status,
        created_at=job.created_at,
        updated_at=job.updated_at,
    )


def _resolve_job_pdf_path(job: EvaluationJob) -> Path:
    """Resolve the on-disk path for a job's uploaded PDF (shared sheet or legacy upload)."""
    return resolve_job_pdf_path(job)


# ─── Excel builder ─────────────────────────────────────────────────────────────

def _build_excel(jobs_data: list[dict]) -> io.BytesIO:
    """
    Build an Excel workbook for one or many evaluation jobs.

    jobs_data: list of dicts containing { job: EvalJobResponse, exam_name: str }
    """
    try:
        import openpyxl
        from openpyxl.styles import Font, PatternFill, Alignment
        from openpyxl.utils import get_column_letter
    except ImportError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="openpyxl is required for Excel export.",
        ) from exc

    wb  = openpyxl.Workbook()
    ws  = wb.active
    ws.title = "Evaluations"

    # ── Header ────────────────────────────────────────────────────────────────
    HEADER_FILL  = PatternFill("solid", fgColor="1E40AF")
    HEADER_FONT  = Font(bold=True, color="FFFFFF", size=11)
    CENTER_ALIGN = Alignment(horizontal="center", vertical="center", wrap_text=True)

    # Determine max questions across all jobs
    max_q = 0
    for entry in jobs_data:
        qr = entry["job"].question_results or []
        max_q = max(max_q, len(qr))

    base_headers = [
        "Exam Name", "Student Name", "Roll No.", "Class", "Section",
        "Status", "Evaluation Date",
    ]
    q_headers = [f"Q{i+1} Marks" for i in range(max_q)] + [f"Q{i+1} Feedback" for i in range(max_q)]
    summary_headers = ["Total Marks", "Max Marks", "Percentage (%)", "Grade", "Pass/Fail"]

    all_headers = base_headers + q_headers + summary_headers

    for col_idx, header in enumerate(all_headers, 1):
        cell = ws.cell(row=1, column=col_idx, value=header)
        cell.font   = HEADER_FONT
        cell.fill   = HEADER_FILL
        cell.alignment = CENTER_ALIGN

    ws.row_dimensions[1].height = 28

    # ── Data rows ─────────────────────────────────────────────────────────────
    PASS_FILL = PatternFill("solid", fgColor="D1FAE5")
    FAIL_FILL = PatternFill("solid", fgColor="FEE2E2")

    for row_idx, entry in enumerate(jobs_data, 2):
        job: EvalJobResponse = entry["job"]
        qr = job.question_results or []

        row_data = [
            entry["exam_name"] or job.exam_id,
            job.student_name  or "—",
            job.student_roll  or "—",
            job.student_class or "—",
            job.student_section or "—",
            job.status,
            job.updated_at.strftime("%Y-%m-%d") if job.updated_at else "—",
        ]

        # Q marks (awarded)
        for i in range(max_q):
            row_data.append(qr[i].awarded_marks if i < len(qr) else "")

        # Q feedback
        for i in range(max_q):
            row_data.append(qr[i].feedback if i < len(qr) else "")

        row_data += [
            job.total_marks  or "",
            job.max_marks    or "",
            job.percentage   or "",
            job.grade        or "",
            job.pass_fail    or "",
        ]

        fill = (
            PASS_FILL if (job.pass_fail or "").lower() == "pass"
            else FAIL_FILL if (job.pass_fail or "").lower() == "fail"
            else None
        )

        for col_idx, value in enumerate(row_data, 1):
            cell = ws.cell(row=row_idx, column=col_idx, value=value)
            if fill:
                cell.fill = fill

    # Auto-width (capped at 40)
    for col_idx in range(1, len(all_headers) + 1):
        col_letter = get_column_letter(col_idx)
        max_len = max(
            (len(str(ws.cell(r, col_idx).value or "")) for r in range(1, len(jobs_data) + 2)),
            default=10,
        )
        ws.column_dimensions[col_letter].width = min(max_len + 3, 40)

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf


# ─── Endpoints ────────────────────────────────────────────────────────────────

# ── POST /evaluations ──────────────────────────────────────────────────────────

@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    response_model=List[EvalJobResponse],
    summary="Upload student answer sheet(s) linked to an exam",
)
async def create_evaluation_jobs(
    current_user: CurrentUser,
    db:           DB,
    exam_id: str = Form(..., description="Exam to evaluate against"),
    files:   List[UploadFile] = File(..., description="Student answer-sheet PDF(s)"),
) -> List[EvalJobResponse]:
    """
    Upload one or more student answer-sheet PDFs and create an EvaluationJob
    for each. The jobs start with status 'uploaded'; run POST /{id}/run to
    trigger AI evaluation.
    """
    _require_teacher(current_user)

    # Validate exam exists and belongs to this teacher (or is accessible)
    exam_result = await db.execute(sa.select(Exam).where(Exam.id == exam_id))
    exam: Exam | None = exam_result.scalar_one_or_none()
    if not exam:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam not found.")

    if not files:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="At least one file is required.",
        )

    # Prepare storage directory
    eval_dir = get_upload_root() / "eval_sheets"
    eval_dir.mkdir(parents=True, exist_ok=True)

    created: list[EvaluationJob] = []

    for upload_file in files:
        content = await upload_file.read()
        if not content:
            continue

        # Validate MIME (accept PDF, image types)
        ct = upload_file.content_type or ""
        fname = upload_file.filename or "file.pdf"
        if not (ct.startswith("application/pdf") or ct.startswith("image/") or fname.lower().endswith(".pdf")):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"File '{fname}' is not a supported type (PDF or image).",
            )

        if len(content) > 50 * 1024 * 1024:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail=f"File '{fname}' exceeds 50 MB limit.",
            )

        job_id   = str(uuid.uuid4())
        ext      = Path(fname).suffix or ".pdf"
        filename = f"{job_id}{ext}"
        disk_path = eval_dir / filename

        disk_path.write_bytes(content)

        # Store path relative to BACKEND_ROOT so resolve_stored_file_path
        # can find it via:  BACKEND_ROOT / "uploads/eval_sheets/{filename}"
        job = EvaluationJob(
            id=job_id,
            teacher_id=str(current_user.id),
            exam_id=exam_id,
            uploaded_pdf=f"uploads/eval_sheets/{filename}",
            original_filename=fname,
            status="uploaded",
        )
        db.add(job)
        created.append(job)

        # First-page student metadata (non-fatal)
        try:
            info = await extract_student_info_from_file(disk_path)
            apply_extracted_to_job(job, info)
        except Exception:
            logger.exception("create_evaluation_jobs: student extract failed job=%s", job_id)

    if not created:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="No valid files were uploaded.",
        )

    await db.flush()
    await db.commit()

    logger.info(
        "create_evaluation_jobs: teacher=%s exam=%s count=%d",
        current_user.id, exam_id, len(created),
    )

    return [_job_to_response(j, exam_name=exam.exam_name) for j in created]


# ── POST /evaluations/from-manual/{manual_eval_id} ─────────────────────────────
# NOTE: Must be registered BEFORE /{job_id} to avoid route conflict.

@router.post(
    "/from-manual/{manual_eval_id}",
    status_code=status.HTTP_200_OK,
    response_model=EvalJobResponse,
    summary="Create or reuse AI evaluation job from a manual evaluation",
)
async def create_evaluation_from_manual(
    manual_eval_id: str,
    current_user: CurrentUser,
    db:           DB,
) -> EvalJobResponse:
    """
    Link an existing manual evaluation to an AI evaluation job.

    Reuses the same answer-sheet PDF and metadata — no duplicate upload or record.
    """
    _require_teacher(current_user)

    job, exam, _manual = await get_or_create_ai_job_from_manual(
        manual_eval_id, str(current_user.id), db,
    )
    await db.commit()
    await db.refresh(job)

    logger.info(
        "create_evaluation_from_manual: teacher=%s manual=%s job=%s",
        current_user.id, manual_eval_id, job.id,
    )
    return _job_to_response(job, exam_name=exam.exam_name)


# ── GET /evaluations ───────────────────────────────────────────────────────────

@router.get(
    "",
    status_code=status.HTTP_200_OK,
    response_model=EvalJobListResponse,
    summary="List evaluation jobs (paginated)",
)
async def list_evaluation_jobs(
    current_user: CurrentUser,
    db:           DB,
    exam_id:   Optional[str] = Query(default=None),
    status_filter: Optional[str] = Query(default=None, alias="status"),
    page:      int = Query(default=1,  ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
) -> EvalJobListResponse:
    _require_teacher(current_user)

    stmt = (
        sa.select(EvaluationJob)
        .where(EvaluationJob.teacher_id == str(current_user.id))
        .order_by(EvaluationJob.created_at.desc())
    )
    if exam_id:
        stmt = stmt.where(EvaluationJob.exam_id == exam_id)
    if status_filter:
        stmt = stmt.where(EvaluationJob.status == status_filter)

    all_jobs = list((await db.execute(stmt)).scalars().all())

    for j in all_jobs:
        await _recover_stale_processing_job(j, db)
    if all_jobs:
        await db.commit()

    # Preload exam names
    exam_ids = {j.exam_id for j in all_jobs}
    exam_names: dict[str, str] = {}
    if exam_ids:
        rows = (await db.execute(
            sa.select(Exam.id, Exam.exam_name).where(Exam.id.in_(exam_ids))
        )).all()
        exam_names = {str(r[0]): r[1] for r in rows}

    total = len(all_jobs)
    pages = max(1, math.ceil(total / page_size))
    start = (page - 1) * page_size
    page_jobs = all_jobs[start: start + page_size]

    return EvalJobListResponse(
        total=total, page=page, page_size=page_size, pages=pages,
        jobs=[_job_to_list_item(j, exam_names.get(j.exam_id)) for j in page_jobs],
    )


# ── GET /evaluations/export ────────────────────────────────────────────────────
# NOTE: Must be registered BEFORE /{job_id} to avoid route conflict.

@router.get(
    "/export",
    summary="Download Excel for all evaluation jobs",
    response_class=StreamingResponse,
)
async def export_all_jobs(
    current_user: CurrentUser,
    db:           DB,
    exam_id: Optional[str] = Query(default=None, description="Filter by exam"),
) -> StreamingResponse:
    _require_teacher(current_user)

    stmt = (
        sa.select(EvaluationJob)
        .where(EvaluationJob.teacher_id == str(current_user.id))
        .order_by(EvaluationJob.created_at.desc())
    )
    if exam_id:
        stmt = stmt.where(EvaluationJob.exam_id == exam_id)

    jobs = list((await db.execute(stmt)).scalars().all())

    exam_ids = {j.exam_id for j in jobs}
    exam_names: dict[str, str] = {}
    if exam_ids:
        rows = (await db.execute(
            sa.select(Exam.id, Exam.exam_name).where(Exam.id.in_(exam_ids))
        )).all()
        exam_names = {str(r[0]): r[1] for r in rows}

    jobs_data = [
        {"job": _job_to_response(j, exam_names.get(j.exam_id)), "exam_name": exam_names.get(j.exam_id, "")}
        for j in jobs
    ]

    buf = _build_excel(jobs_data)
    filename = f"evaluations_{datetime.utcnow().strftime('%Y%m%d_%H%M%S')}.xlsx"

    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ── GET /evaluations/{job_id} ──────────────────────────────────────────────────

@router.get(
    "/{job_id}",
    status_code=status.HTTP_200_OK,
    response_model=EvalJobResponse,
    summary="Get single evaluation job",
)
async def get_evaluation_job(
    job_id:       str,
    current_user: CurrentUser,
    db:           DB,
) -> EvalJobResponse:
    _require_teacher(current_user)
    job  = await _get_job(job_id, str(current_user.id), db)
    await _recover_stale_processing_job(job, db)
    await db.commit()
    exam = await _get_exam_with_questions(job.exam_id, db)
    return _job_to_response(job, exam_name=exam.exam_name)


# ── PUT /evaluations/{job_id} ──────────────────────────────────────────────────

@router.put(
    "/{job_id}",
    status_code=status.HTTP_200_OK,
    response_model=EvalJobResponse,
    summary="Update student info and/or question results",
)
async def update_evaluation_job(
    job_id:       str,
    payload:      EvalJobUpdate,
    current_user: CurrentUser,
    db:           DB,
) -> EvalJobResponse:
    _require_teacher(current_user)
    job  = await _get_job(job_id, str(current_user.id), db)
    exam = await _get_exam_with_questions(job.exam_id, db)

    sent = payload.model_fields_set
    if "student_name"    in sent: job.student_name    = payload.student_name
    if "student_roll"    in sent: job.student_roll    = payload.student_roll
    if "student_class"   in sent: job.student_class   = payload.student_class
    if "student_section" in sent: job.student_section = payload.student_section
    if "status"          in sent and payload.status: job.status = payload.status

    if "question_results" in sent and payload.question_results is not None:
        raw = [q.model_dump() for q in payload.question_results]
        job.question_results = json.dumps(raw)

        # Recompute aggregate marks from the edited results
        total = round(sum(q.awarded_marks for q in payload.question_results), 1)
        mx    = round(sum(q.max_marks     for q in payload.question_results), 1)
        pct   = round(total / mx * 100, 1) if mx > 0 else 0.0
        job.total_marks = total
        job.max_marks   = mx
        job.percentage  = pct
        job.grade       = letter_grade(pct)
        job.pass_fail   = pass_fail_label(pct)

    job.updated_at = datetime.utcnow()
    await db.flush()
    await sync_ai_results_to_manual(job, db)
    if not job.manual_evaluation_id:
        try:
            from services.topic_analytics_service import refresh_topic_analytics_for_job  # noqa: PLC0415
            await refresh_topic_analytics_for_job(job, db)
        except Exception:
            logger.exception(
                "update_evaluation_job: topic analytics refresh failed job=%s", job_id,
            )
    await db.commit()

    logger.info("update_evaluation_job: teacher=%s job=%s", current_user.id, job_id)
    return _job_to_response(job, exam_name=exam.exam_name)


def _mapping_response_from_audit(job_id: str, audit: dict) -> MappingResponse:
    return MappingResponse(
        job_id=job_id,
        blocks=[AnswerBlockItem(**b) for b in audit.get("blocks", [])],
        mappings=[
            QuestionMappingItem(
                question_number=m["question_number"],
                question_text=None,
                answer_block_id=m.get("answer_block_id"),
                answer_text=m.get("answer_text", ""),
                confidence_pct=int(m.get("confidence_pct") or round(float(m.get("confidence", 0)) * 100)),
                needs_review=bool(m.get("needs_review")),
                mapping_method=m.get("mapping_method", ""),
            )
            for m in audit.get("mappings", [])
        ],
        structured_questions=audit.get("structured_questions", []),
        global_confidence_pct=int(
            audit.get("global_confidence_pct")
            or round(float(audit.get("global_confidence", 0)) * 100)
        ),
        unanswered=audit.get("unanswered", []),
        audit_log=audit.get("audit_log", []),
    )


@router.get(
    "/{job_id}/mapping",
    status_code=status.HTTP_200_OK,
    response_model=MappingResponse,
    summary="Get answer-block to question mapping for teacher review",
)
async def get_evaluation_mapping(
    job_id: str,
    current_user: CurrentUser,
    db: DB,
) -> MappingResponse:
    _require_teacher(current_user)
    job = await _get_job(job_id, str(current_user.id), db)
    exam = await _get_exam_with_questions(job.exam_id, db)
    payload = parse_extracted_payload(job.extracted_text)
    audit = payload.get("mapping_audit")

    if not audit:
        raw_lines = []
        ocr_text = payload.get("raw_text") or job.extracted_text or ""
        engine_result = run_question_mapping_engine(
            ocr_text, exam.questions, raw_lines=raw_lines if raw_lines else None,
        )
        audit = mapping_audit_payload(engine_result)

    return _mapping_response_from_audit(job_id, audit)


@router.put(
    "/{job_id}/mapping",
    status_code=status.HTTP_200_OK,
    response_model=EvalRunResponse,
    summary="Apply manual answer-to-question mapping and optionally re-grade",
)
async def update_evaluation_mapping(
    job_id: str,
    body: MappingUpdateRequest,
    current_user: CurrentUser,
    db: DB,
) -> EvalRunResponse:
    _require_teacher(current_user)
    job = await _get_job(job_id, str(current_user.id), db)
    exam = await _get_exam_with_questions(job.exam_id, db)
    payload = parse_extracted_payload(job.extracted_text)
    ocr_text = payload.get("raw_text") or ""

    engine_result = run_question_mapping_engine(
        ocr_text, exam.questions, raw_lines=None,
    )
    assignments = [
        {
            "question_number": a.question_number,
            "block_id": a.block_id,
            "answer_text": a.answer_text,
        }
        for a in body.assignments
    ]
    updated = apply_manual_mappings(engine_result, assignments)
    audit = mapping_audit_payload(updated)

    sorted_qs = sorted(exam.questions, key=lambda q: q.question_number)
    q_numbers = [q.question_number for q in sorted_qs]
    student_answers = {q: "" for q in q_numbers}
    mapping_by_q: dict[int, float] = {}
    segmented: list[dict] = []

    for m in updated.mappings:
        mapping_by_q[m.question_number] = m.confidence
        if m.answer_text.strip():
            student_answers[m.question_number] = m.answer_text
            segmented.append({
                "question_number": m.question_number,
                "answer_text": m.answer_text,
                "page": m.page,
                "confidence": m.confidence,
                "confidence_pct": m.confidence_pct,
                "answer_block_id": m.answer_block_id,
                "needs_review": m.needs_review,
                "mapping_method": m.mapping_method,
            })

    if body.regrade:
        ocr_conf = 55.0
        rerun = await rerun_grading_with_mappings(
            job,
            exam,
            student_answers=student_answers,
            mapping_by_q=mapping_by_q,
            ocr_confidence=ocr_conf,
            segmented_answers=segmented,
            mapping_audit=audit,
        )
        apply_results_to_job(
            job,
            extracted_text=ocr_text,
            raw_ocr_text=ocr_text,
            segmented_answers=segmented,
            mapping_audit=audit,
            question_results=rerun["question_results"],
            status="needs_teacher_review" if rerun["needs_teacher_review"] else "ready_for_review",
        )
        await sync_ai_results_to_manual(job, db)
        message = rerun["summary_message"]
    else:
        from services.evaluation_result_service import serialize_extracted_payload
        job.extracted_text = serialize_extracted_payload(ocr_text, segmented, mapping_audit=audit)
        job.status = "needs_teacher_review"
        message = "Answer mapping saved. Run re-grade to apply marks."

    job.updated_at = datetime.utcnow()
    await db.commit()
    return EvalRunResponse(
        message=message,
        job=_job_to_response(job, exam_name=exam.exam_name),
    )


# ── POST /evaluations/{job_id}/run ─────────────────────────────────────────────

@router.post(
    "/{job_id}/run",
    status_code=status.HTTP_200_OK,
    response_model=EvalRunResponse,
    summary="Run AI evaluation on an uploaded answer sheet",
)
async def run_evaluation(
    job_id:       str,
    current_user: CurrentUser,
    db:           DB,
) -> EvalRunResponse:
    """
    Run the real AI evaluation pipeline for a single job.

    1. OCR-extracts text from the uploaded student answer sheet.
    2. Matches each detected answer to the saved answer-key questions.
    3. Awards marks by comparing student text, model answer, and keywords.
    4. Stores per-question results + aggregate marks in the database.
    5. Advances status to 'ready_for_review' (or 'failed' on any error).
    """
    _require_teacher(current_user)
    t0 = time.perf_counter()
    pipeline: dict = {}
    final_status = "unknown"

    logger.info(
        "run_evaluation: START job=%s teacher=%s timeout_sec=%d",
        job_id, current_user.id, _OCR_PIPELINE_TIMEOUT_SEC,
    )

    try:
        job  = await _get_job(job_id, str(current_user.id), db)
        exam = await _get_exam_with_questions(job.exam_id, db)

        manual: ManualEvaluation | None = None
        if job.manual_evaluation_id:
            manual_result = await db.execute(
                sa.select(ManualEvaluation).where(
                    ManualEvaluation.id == job.manual_evaluation_id,
                )
            )
            manual = manual_result.scalar_one_or_none()

        grading_questions = build_grading_questions(exam, manual) if manual else None

        if not exam.questions:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=(
                    "This exam has no answer-key questions. "
                    "Go to the Exam page and add questions (or run OCR) before evaluating."
                ),
            )

        from services.exam_readiness_service import assert_exam_ready_for_evaluation  # noqa: PLC0415
        assert_exam_ready_for_evaluation(exam, require_finalized=True)

        stored_before = job.uploaded_pdf
        disk_path = _resolve_job_pdf_path(job)
        if job.uploaded_pdf != stored_before:
            await db.flush()

        if not disk_path.is_file():
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Uploaded answer sheet PDF not found on the server.",
            )

        extracted_info: dict = {}
        if job.sheet_id:
            sheet_result = await db.execute(
                sa.select(AnswerSheet).where(AnswerSheet.id == job.sheet_id)
            )
            linked_sheet = sheet_result.scalar_one_or_none()
            if linked_sheet:
                if not linked_sheet.extracted_student_info:
                    extracted_info = await extract_and_persist_sheet_info(db, linked_sheet)
                else:
                    extracted_info = linked_sheet.extracted_student_info or {}
        if not extracted_info:
            extracted_info = await extract_student_info_from_file(disk_path)
        apply_extracted_to_job(job, extracted_info)
        if manual:
            apply_extracted_to_manual(manual, extracted_info)

        job.status = "ocr_processing"
        job.error_message = None
        job.updated_at = datetime.utcnow()
        await db.flush()
        await db.commit()
        logger.info(
            "run_evaluation: job=%s status=ocr_processing OCR started pdf=%s",
            job_id, disk_path,
        )

        try:
            pipeline = await asyncio.wait_for(
                run_evaluation_pipeline(
                    job, exam, disk_path,
                    grading_questions=grading_questions,
                ),
                timeout=_OCR_PIPELINE_TIMEOUT_SEC,
            )
        except asyncio.TimeoutError as exc:
            logger.error(
                "run_evaluation: OCR TIMEOUT job=%s after %.2fs",
                job_id, time.perf_counter() - t0,
            )
            await _fail_job_with_fresh_session(job_id, "OCR Timeout", exc=exc)
            raise HTTPException(
                status_code=status.HTTP_504_GATEWAY_TIMEOUT,
                detail="OCR Timeout",
            ) from exc

        logger.info(
            "run_evaluation: job=%s OCR finished elapsed=%.2fs",
            job_id, time.perf_counter() - t0,
        )

        job.status = "ocr_complete"
        job.extracted_text = pipeline.get("ocr_text") or None
        job.updated_at = datetime.utcnow()
        await db.flush()
        logger.info("run_evaluation: job=%s status=ocr_complete", job_id)

        job.status = "ai_evaluating"
        job.updated_at = datetime.utcnow()
        await db.flush()
        logger.info("run_evaluation: job=%s status=ai_evaluating", job_id)

        persist_pipeline_results(job, pipeline, status="ready_for_review")
        await sync_ai_results_to_manual(job, db)
        if not job.manual_evaluation_id:
            try:
                from services.topic_analytics_service import refresh_topic_analytics_for_job  # noqa: PLC0415
                await refresh_topic_analytics_for_job(job, db)
            except Exception:
                logger.exception(
                    "run_evaluation: topic analytics refresh failed job=%s", job_id,
                )
        job.updated_at = datetime.utcnow()
        await db.flush()
        await db.commit()
        final_status = job.status

        logger.info(
            "run_evaluation: job=%s database updated final_status=%s elapsed=%.2fs",
            job_id, final_status, time.perf_counter() - t0,
        )

    except HTTPException:
        raise

    except EvaluationPipelineError as exc:
        logger.error(
            "run_evaluation: pipeline error job=%s elapsed=%.2fs — %s",
            job_id, time.perf_counter() - t0, exc,
            exc_info=True,
        )
        await _fail_job_with_fresh_session(job_id, str(exc), exc=exc)
        try:
            job.status = "failed"
            job.error_message = _format_failure_message(str(exc), exc)
            job.updated_at = datetime.utcnow()
            await db.flush()
            await db.commit()
        except Exception:
            pass
        final_status = "failed"
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc

    except asyncio.CancelledError as exc:
        logger.error(
            "run_evaluation: CANCELLED job=%s elapsed=%.2fs",
            job_id, time.perf_counter() - t0,
            exc_info=True,
        )
        await _fail_job_with_fresh_session(
            job_id, "Request cancelled during OCR processing", exc=exc,
        )
        final_status = "failed"
        raise

    except Exception as exc:
        logger.exception(
            "run_evaluation: failed job=%s elapsed=%.2fs",
            job_id, time.perf_counter() - t0,
        )
        await _fail_job_with_fresh_session(job_id, f"Evaluation failed: {exc}", exc=exc)
        try:
            job.status = "failed"
            job.error_message = _format_failure_message(f"Evaluation failed: {exc}", exc)
            job.updated_at = datetime.utcnow()
            await db.flush()
            await db.commit()
        except Exception:
            pass
        final_status = "failed"
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Evaluation failed: {exc}",
        ) from exc

    finally:
        elapsed = time.perf_counter() - t0
        logger.info(
            "run_evaluation: FINALLY job=%s elapsed=%.2fs reported_final_status=%s",
            job_id, elapsed, final_status,
        )
        if final_status in _PROCESSING_STATUSES or final_status == "unknown":
            await _ensure_not_stuck_processing(job_id)

    msg = pipeline.get("summary_message", "AI evaluation complete.")
    job  = await _get_job(job_id, str(current_user.id), db)
    exam = await _get_exam_with_questions(job.exam_id, db)

    logger.info(
        "run_evaluation: DONE job=%s score=%.1f/%.1f pct=%.1f grade=%s status=%s",
        job_id, job.total_marks or 0, job.max_marks or 0,
        job.percentage or 0, job.grade or "", job.status,
    )

    return EvalRunResponse(message=msg, job=_job_to_response(job, exam_name=exam.exam_name))


# ── GET /evaluations/{job_id}/pdf ──────────────────────────────────────────────

@router.get(
    "/{job_id}/pdf",
    summary="Stream the uploaded student answer-sheet PDF",
    response_class=FileResponse,
)
async def get_evaluation_pdf(
    job_id:       str,
    current_user: CurrentUser,
    db:           DB,
) -> FileResponse:
    _require_teacher(current_user)
    job = await _get_job(job_id, str(current_user.id), db)

    stored_before = job.uploaded_pdf
    disk_path = _resolve_job_pdf_path(job)
    if job.uploaded_pdf != stored_before:
        await db.commit()

    stored = (job.uploaded_pdf or "").replace("\\", "/")

    logger.info(
        "get_evaluation_pdf: job=%s stored=%r resolved=%s exists=%s",
        job_id, stored, disk_path, disk_path.is_file(),
    )

    if not disk_path.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=(
                f"The uploaded PDF for this evaluation could not be found on the server. "
                f"Stored path: {stored!r}"
            ),
        )

    media_type = mimetypes.guess_type(str(disk_path))[0] or "application/pdf"
    return FileResponse(
        path=str(disk_path),
        media_type=media_type,
        filename=job.original_filename or "answer_sheet.pdf",
        headers={"Cache-Control": "private, no-store"},
    )


# ── GET /evaluations/{job_id}/export ──────────────────────────────────────────

@router.get(
    "/{job_id}/export",
    summary="Download Excel for a single evaluation job",
    response_class=StreamingResponse,
)
async def export_single_job(
    job_id:       str,
    current_user: CurrentUser,
    db:           DB,
) -> StreamingResponse:
    _require_teacher(current_user)
    job  = await _get_job(job_id, str(current_user.id), db)
    exam = await _get_exam_with_questions(job.exam_id, db)

    jobs_data = [
        {"job": _job_to_response(job, exam.exam_name), "exam_name": exam.exam_name}
    ]
    buf      = _build_excel(jobs_data)
    safe     = (job.student_name or job.original_filename or job_id).replace(" ", "_")
    filename = f"evaluation_{safe}_{datetime.utcnow().strftime('%Y%m%d')}.xlsx"

    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ── DELETE /evaluations/{job_id} ───────────────────────────────────────────────

@router.delete(
    "/{job_id}",
    status_code=status.HTTP_200_OK,
    summary="Delete an evaluation job and its uploaded file",
)
async def delete_evaluation_job(
    job_id:       str,
    current_user: CurrentUser,
    db:           DB,
) -> dict:
    _require_teacher(current_user)
    job = await _get_job(job_id, str(current_user.id), db)

    # Delete file from disk (non-fatal if missing)
    try:
        disk_path = resolve_stored_file_path(job.uploaded_pdf)
        if disk_path.is_file():
            disk_path.unlink()
    except Exception as exc:
        logger.warning("delete_evaluation_job: could not remove file: %s", exc)

    await db.delete(job)
    await db.commit()

    logger.info("delete_evaluation_job: teacher=%s job=%s", current_user.id, job_id)
    return {"message": "Evaluation job deleted."}
