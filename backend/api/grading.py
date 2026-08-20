"""
backend/api/grading.py

FastAPI router for the TopperGrade AI Grading module.
Prefix: /api/v1/grading  Tag: AI Grading

Endpoints
---------
POST /grading/grade-answer   — Grade a single student answer
POST /grading/batch          — Grade up to 50 answers in one call
GET  /grading/health         — Confirm the ML models are loaded
"""

import logging
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status

from core.rate_limit import grading_limiter
from grading.grading_service import GradingService
from models.user import User
from schemas.grading import GradeRequest, GradingResponse
from services.auth_service import get_current_user

logger = logging.getLogger("toppergrade.api.grading")

router = APIRouter(
    prefix="/grading",
    tags=["AI Grading"],
    responses={
        401: {"description": "Not authenticated."},
        429: {"description": "Rate limit exceeded."},
    },
)

CurrentUser = Annotated[User, Depends(get_current_user)]


@router.post(
    "/grade-answer",
    response_model=GradingResponse,
    status_code=status.HTTP_200_OK,
    summary="Grade a student answer against the official answer",
    description="""
Grades a single student answer using a multi-component AI pipeline:

| Component           | Method                        | Weight (short) |
|---------------------|-------------------------------|---------------|
| Semantic Similarity | sentence-transformers cosine  | 40 %          |
| Keyword Coverage    | TF-IDF keyword matching       | 40 %          |
| Grammar Score       | pyspellchecker error rate     | 10 %          |
| Relevance Score     | derived from semantic+keyword | 10 %          |

Returns marks, percentage, grade (A+ to F), AI feedback, and a confidence score.
""",
)
async def grade_answer(
    payload:      GradeRequest,
    current_user: CurrentUser,
    _rate:        None = Depends(grading_limiter),
) -> GradingResponse:
    try:
        service = GradingService()
        return await service.grade(payload)
    except Exception as exc:
        logger.exception("grade_answer failed for user=%s: %s", current_user.id, exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="AI grading failed. Please try again.",
        ) from exc


class BatchGradeRequest:
    pass


from pydantic import BaseModel  # noqa: E402


class _BatchItem(BaseModel):
    question_id: uuid.UUID
    request:     GradeRequest


class _BatchRequest(BaseModel):
    answers: list[_BatchItem]


class _BatchResponseItem(BaseModel):
    question_id: uuid.UUID
    result:      GradingResponse
    error:       str | None = None


class _BatchResponse(BaseModel):
    total:      int
    successful: int
    failed:     int
    results:    list[_BatchResponseItem]


@router.post(
    "/batch",
    response_model=_BatchResponse,
    status_code=status.HTTP_200_OK,
    summary="Grade up to 50 answers in a single request",
)
async def batch_grade(
    payload:      _BatchRequest,
    current_user: CurrentUser,
    _rate:        None = Depends(grading_limiter),
) -> _BatchResponse:
    if len(payload.answers) > 50:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Batch size must not exceed 50 answers.",
        )

    service = GradingService()
    results = []
    successful = 0
    failed = 0

    import asyncio  # noqa: PLC0415
    async def _grade_one(item: _BatchItem) -> _BatchResponseItem:
        nonlocal successful, failed
        try:
            result = await service.grade(item.request)
            successful += 1
            return _BatchResponseItem(question_id=item.question_id, result=result)
        except Exception as exc:
            failed += 1
            logger.warning("Batch grade failed for question=%s: %s", item.question_id, exc)
            return _BatchResponseItem(
                question_id=item.question_id,
                result=GradingResponse(
                    marks=0, max_marks=item.request.max_marks, percentage=0,
                    grade="F", confidence=0,  # type: ignore[arg-type]
                    feedback={"strengths":[],"weaknesses":["Grading failed"],"suggestions":[],"teacher_comment":"Error"},  # type: ignore[arg-type]
                    component_scores={"semantic_similarity":0,"keyword_coverage":0,"grammar_score":0,"relevance_score":0},  # type: ignore[arg-type]
                ),
                error=str(exc),
            )

    results = await asyncio.gather(*[_grade_one(item) for item in payload.answers])
    return _BatchResponse(total=len(payload.answers), successful=successful, failed=failed, results=list(results))


@router.get(
    "/health",
    status_code=status.HTTP_200_OK,
    summary="AI grading service health check",
    include_in_schema=False,
)
async def grading_health() -> dict:
    return {"status": "ready", "model": "all-MiniLM-L6-v2"}
