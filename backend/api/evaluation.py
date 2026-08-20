"""
api/evaluation.py

FastAPI router for the TopperGrade AI Answer Sheet Evaluation Engine.
Prefix: /api/v1/evaluation   Tag: Evaluation

Endpoints
---------
POST  /evaluation/evaluate          — full paper evaluation (primary endpoint)
POST  /evaluation/evaluate-from-ocr — evaluate from a completed OCR response object
GET   /evaluation/health            — engine readiness probe (no auth required)

Security
--------
All POST endpoints require a valid JWT Bearer token (any role).

Rate limiting
-------------
10 evaluations per user per 60 s.
A full-paper evaluation calls the AI grading engine once per detected question,
making it significantly more compute-intensive than a single grading request.
"""

from __future__ import annotations

import logging
import time
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, status

from core.rate_limit import evaluation_limiter
from models.user import User
from schemas.evaluation import EvaluationRequest, EvaluationResponse
from services.auth_service import get_current_user
from services.evaluation_service import EvaluationService

logger = logging.getLogger("toppergrade.api.evaluation")

# ─── Router ───────────────────────────────────────────────────────────────────

router = APIRouter(
    prefix="/evaluation",
    tags=["Evaluation"],
    responses={
        401: {"description": "Authentication required."},
        422: {"description": "Validation error or no detectable questions in text."},
        429: {"description": "Rate limit exceeded — try again later."},
    },
)

CurrentUser = Annotated[User, Depends(get_current_user)]


# ═══════════════════════════════════════════════════════════════════════════════
# POST /evaluate
# ═══════════════════════════════════════════════════════════════════════════════

@router.post(
    "/evaluate",
    response_model=EvaluationResponse,
    status_code=status.HTTP_200_OK,
    summary="Evaluate a full answer sheet against an answer key",
    description="""
Evaluate an entire student answer sheet in one call.

### How it works

1. **Question detection** — both `student_text` and `answer_key_text` are scanned
   for standard question markers (Q1, Q.1, 1., 1), (1), Question 1, Ans 1, …).
2. **Mark distribution** — total marks are split equally across detected questions
   unless `per_question_marks` is provided.
3. **Per-question AI grading** — each question is graded using:
   - Semantic similarity (sentence-transformers `all-MiniLM-L6-v2`)
   - Keyword coverage (TF-IDF extraction)
   - Grammar evaluation (pyspellchecker)
   - Relevance score (weighted combination)
4. **Aggregation** — total marks, percentage, and overall grade are computed.
5. **Feedback** — each question receives a teacher-level comment.

### Grade scale

| Grade | Percentage |
|-------|-----------|
| A+    | ≥ 90 %    |
| A     | ≥ 80 %    |
| B+    | ≥ 70 %    |
| B     | ≥ 60 %    |
| C     | ≥ 50 %    |
| D     | ≥ 40 %    |
| F     | < 40 %    |

### Tips

- Keep question markers consistent between the student sheet and answer key.
- Set `include_details: true` to receive per-question component scores for
  diagnostic insight (semantic, keyword, grammar, relevance).
- For multi-page PDFs, concatenate page texts before sending (or use the
  `/evaluation/evaluate-from-ocr` endpoint with the OCR module's response).
""",
    responses={
        200: {
            "description": "Evaluation completed successfully.",
            "content": {
                "application/json": {
                    "example": {
                        "status": "success",
                        "total_marks": 87.0,
                        "max_marks": 100.0,
                        "percentage": 87.0,
                        "grade": "A",
                        "questions_evaluated": 10,
                        "questions_attempted": 9,
                        "processing_time_ms": 3420.5,
                        "questions": [
                            {
                                "question": "Q1",
                                "marks_awarded": 8.0,
                                "max_marks": 10.0,
                                "feedback": "Good attempt — revise the light-dependent reactions.",
                                "percentage": 80.0,
                                "grade": "A",
                                "component_scores": None,
                                "student_answered": True,
                            },
                            {
                                "question": "Q2",
                                "marks_awarded": 0.0,
                                "max_marks": 10.0,
                                "feedback": "Not attempted.",
                                "percentage": 0.0,
                                "grade": "F",
                                "component_scores": None,
                                "student_answered": False,
                            },
                        ],
                    }
                }
            },
        },
    },
)
async def evaluate(
    payload: EvaluationRequest,
    current_user: CurrentUser,
    _rate: None = Depends(evaluation_limiter),
) -> EvaluationResponse:
    """
    Full-paper evaluation endpoint.

    Accepts the complete student OCR text and answer key, detects questions
    automatically, grades each one with AI, and returns the aggregated result.
    """
    timer_start = time.perf_counter()

    logger.info(
        "evaluate: user=%s student_text_len=%d answer_key_len=%d max_marks=%.1f",
        current_user.id,
        len(payload.student_text),
        len(payload.answer_key_text),
        payload.total_max_marks,
    )

    service = EvaluationService()

    try:
        result = await service.evaluate(payload, timer_start=timer_start)

    except ValueError as exc:
        logger.warning("evaluate: validation error — %s", exc)
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc

    except HTTPException:
        raise

    except Exception as exc:
        logger.exception("evaluate: unexpected error for user=%s", current_user.id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An unexpected error occurred during evaluation.",
        ) from exc

    logger.info(
        "evaluate: SUCCESS user=%s questions=%d marks=%.1f/%.1f grade=%s time=%.0fms",
        current_user.id,
        result.questions_evaluated,
        result.total_marks,
        result.max_marks,
        result.grade.value,
        result.processing_time_ms,
    )

    return result


# ═══════════════════════════════════════════════════════════════════════════════
# POST /evaluate-from-ocr
# ═══════════════════════════════════════════════════════════════════════════════

@router.post(
    "/evaluate-from-ocr",
    response_model=EvaluationResponse,
    status_code=status.HTTP_200_OK,
    summary="Evaluate using OCR module output (convenience endpoint)",
    description="""
Convenience endpoint for the common workflow:

    1. Upload answer sheet → POST /ocr/extract-text → OcrResponse
    2. Feed OcrResponse.pages into this endpoint alongside the answer key text.

This endpoint concatenates multi-page OCR output into a single student text
block before running the same evaluation pipeline as `/evaluate`.

### Request body

```json
{
    "ocr_pages": [
        { "page": 1, "text": "Q1. Photosynthesis ...", "confidence": 97.4 }
    ],
    "answer_key_text": "Q1. Photosynthesis is the process ...",
    "total_max_marks": 100,
    "question_type": "short_answer",
    "include_details": false
}
```
""",
)
async def evaluate_from_ocr(
    payload: dict[str, Any],
    current_user: CurrentUser,
    _rate: None = Depends(evaluation_limiter),
) -> EvaluationResponse:
    """
    Evaluate from an OCR response object.

    Concatenates multi-page OCR text and delegates to the standard evaluate pipeline.
    """
    timer_start = time.perf_counter()

    # ── Extract OCR pages ─────────────────────────────────────────────────────
    ocr_pages: list[dict] = payload.get("ocr_pages", [])
    if not ocr_pages:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="'ocr_pages' must be a non-empty list of OCR page objects.",
        )

    # Sort by page number and concatenate text
    try:
        sorted_pages  = sorted(ocr_pages, key=lambda p: int(p.get("page", 0)))
        student_text  = "\n\n".join(
            str(p.get("text", "")).strip()
            for p in sorted_pages
            if p.get("text", "").strip()
        )
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Invalid 'ocr_pages' format: {exc}",
        ) from exc

    if not student_text.strip():
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="No readable text found in the provided OCR pages.",
        )

    # ── Build EvaluationRequest from the remaining fields ─────────────────────
    answer_key_text = payload.get("answer_key_text", "")
    if not answer_key_text:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="'answer_key_text' is required.",
        )

    try:
        eval_request = EvaluationRequest(
            student_text       = student_text,
            answer_key_text    = str(answer_key_text),
            total_max_marks    = float(payload.get("total_max_marks", 100)),
            per_question_marks = payload.get("per_question_marks"),
            question_type      = payload.get("question_type", "short_answer"),
            include_details    = bool(payload.get("include_details", False)),
        )
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Request validation error: {exc}",
        ) from exc

    logger.info(
        "evaluate_from_ocr: user=%s pages=%d concatenated_len=%d",
        current_user.id, len(ocr_pages), len(student_text),
    )

    service = EvaluationService()

    try:
        result = await service.evaluate(eval_request, timer_start=timer_start)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    except Exception as exc:
        logger.exception("evaluate_from_ocr: unexpected error for user=%s", current_user.id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An unexpected error occurred during evaluation.",
        ) from exc

    return result


# ═══════════════════════════════════════════════════════════════════════════════
# GET /health
# ═══════════════════════════════════════════════════════════════════════════════

@router.get(
    "/health",
    status_code=status.HTTP_200_OK,
    summary="Evaluation engine readiness probe",
    include_in_schema=True,
    tags=["Evaluation"],
)
async def evaluation_health() -> dict:
    """
    Checks whether the AI evaluation engine dependencies are importable.

    Does NOT run inference.
    Returns 200 with engine availability status in the body.
    """
    engines: dict[str, str] = {}

    try:
        from sentence_transformers import SentenceTransformer  # noqa: F401
        engines["sentence_transformers"] = "available"
    except ImportError:
        engines["sentence_transformers"] = "not installed"

    try:
        from sklearn.feature_extraction.text import TfidfVectorizer  # noqa: F401
        engines["sklearn"] = "available"
    except ImportError:
        engines["sklearn"] = "not installed"

    try:
        from spellchecker import SpellChecker  # noqa: F401
        engines["pyspellchecker"] = "available"
    except ImportError:
        engines["pyspellchecker"] = "not installed"

    ready = all(v == "available" for v in engines.values())

    return {
        "status": "ready" if ready else "degraded",
        "engines": engines,
    }
