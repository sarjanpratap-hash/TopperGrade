"""
api/debug.py

Debug endpoints for development and OCR troubleshooting.
Prefix: /api/v1/debug
"""

from __future__ import annotations

import logging
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from api.evaluation_pipeline import _get_job, _require_teacher, _resolve_job_pdf_path
from database.config import AsyncSessionLocal
from models.user import User
from services.auth_service import get_current_user
from services.student_ocr_service import run_student_ocr

logger = logging.getLogger("toppergrade.api.debug")

router = APIRouter(
    prefix="/debug",
    tags=["Debug"],
    responses={401: {"description": "Authentication required."}},
)

CurrentUser = Annotated[User, Depends(get_current_user)]


async def _get_db():
    async with AsyncSessionLocal() as db:
        yield db


DB = Annotated[AsyncSession, Depends(_get_db)]


@router.get(
    "/student-ocr/{evaluation_id}",
    status_code=status.HTTP_200_OK,
    summary="Run OCR on a student answer sheet and return raw per-page output",
)
async def debug_student_ocr(
    evaluation_id: str,
    current_user: CurrentUser,
    db:           DB,
) -> dict[str, Any]:
    """
    Debug-only endpoint — runs OCR on the uploaded student PDF and returns
    raw text per page WITHOUT running AI evaluation or grading.

    Response pages[] each contain:
      page, raw_text, lines, confidence
    """
    _require_teacher(current_user)
    job = await _get_job(evaluation_id, str(current_user.id), db)

    stored_before = job.uploaded_pdf
    disk_path = _resolve_job_pdf_path(job)
    if job.uploaded_pdf != stored_before:
        await db.commit()

    if not disk_path.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Uploaded PDF not found. Stored path: {job.uploaded_pdf!r}",
        )

    logger.info(
        "debug_student_ocr: evaluation_id=%s resolved=%s exists=%s",
        evaluation_id, disk_path, disk_path.is_file(),
    )

    result = await run_student_ocr(disk_path, evaluation_id=evaluation_id)

    # Persist extracted text on the job for inspection (no grading)
    if result.get("full_text"):
        job.extracted_text = result["full_text"]
        job.status = "ocr_complete"
        await db.commit()

    return result
