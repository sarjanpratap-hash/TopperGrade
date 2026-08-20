"""
api/ocr.py

FastAPI router for the TopperGrade OCR module.
Prefix: /api/v1/ocr   Tag: OCR

Endpoints
---------
POST  /ocr/extract-text       — extract page-level text from an uploaded file
GET   /ocr/health             — OCR engine readiness probe (no auth required)

Security
--------
POST /extract-text requires a valid JWT Bearer token.
Both TEACHER and ADMIN roles are accepted; STUDENT role is also permitted so
students can preview their own answer-sheet scans.

File constraints
----------------
| Format | Max size | Notes                            |
|--------|----------|----------------------------------|
| PDF    | 50 MB    | Multi-page; each page extracted  |
| PNG    | 50 MB    | Single page                      |
| JPG    | 50 MB    | Single page                      |
| JPEG   | 50 MB    | Single page                      |

Rate limiting
-------------
5 requests per user per 60 s (OCR is CPU-heavy and slow).
"""

from __future__ import annotations

import logging
import time
from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status

from core.rate_limit import ocr_limiter
from models.user import User
from schemas.ocr import OcrResponse
from services.auth_service import get_current_user
from services.ocr_service import OcrService

logger = logging.getLogger("toppergrade.api.ocr")

# ─── Router ───────────────────────────────────────────────────────────────────

router = APIRouter(
    prefix="/ocr",
    tags=["OCR"],
    responses={
        401: {"description": "Authentication required."},
        415: {"description": "Unsupported file type (PDF, PNG, JPG, JPEG only)."},
        413: {"description": "File exceeds the 50 MB size limit."},
        422: {"description": "File is empty, corrupted, or OCR produced no output."},
        429: {"description": "Rate limit exceeded — try again later."},
    },
)

CurrentUser = Annotated[User, Depends(get_current_user)]


# ═══════════════════════════════════════════════════════════════════════════════
# POST /extract-text
# ═══════════════════════════════════════════════════════════════════════════════

@router.post(
    "/extract-text",
    response_model=OcrResponse,
    status_code=status.HTTP_200_OK,
    summary="Extract text from an answer sheet (PDF, PNG, JPG, JPEG)",
    description="""
Upload an answer-sheet file and receive the full extracted text, broken down
by page with per-page confidence scores.

### Processing pipeline

1. **Extension + magic-byte validation** — rejects misnamed or corrupted files.
2. **PDF → images** — each PDF page is rasterised at 200 DPI using `pdf2image`.
3. **Image preprocessing** — grayscale, CLAHE contrast equalisation, denoising,
   adaptive binarisation (handles dark scans and phone photos).
4. **OCR inference**
   - **Primary**: PaddleOCR (`all-MiniLM` angle classifier, supports English + Hindi)
   - **Fallback**: Tesseract OCR — used automatically when PaddleOCR is unavailable
     or average confidence falls below `OCR_MIN_CONFIDENCE`.
5. **Aggregation** — raw text lines are grouped by page, joined in reading order,
   and confidence is averaged per page (converted to a percentage).

### Response

```json
{
  "status": "success",
  "file_name": "sheet_01.pdf",
  "file_type": "pdf",
  "total_pages": 2,
  "processing_time_ms": 1420.5,
  "pages": [
    { "page": 1, "text": "Q1. Photosynthesis is ...", "confidence": 97.4, "word_count": 82 },
    { "page": 2, "text": "Q3. The mitochondria ...", "confidence": 94.1, "word_count": 61 }
  ]
}
```

### Notes

- Confidence is a **percentage** (0 – 100).  Values above 90 indicate high-quality
  extraction; below 60 suggests image quality issues.
- Multi-page PDFs return one entry per page, sorted by page number.
- Processing a 10-page A4 PDF typically takes 5 – 15 seconds depending on
  image quality and whether a GPU is available.
""",
    responses={
        200: {
            "description": "Text extracted successfully.",
            "content": {
                "application/json": {
                    "example": {
                        "status": "success",
                        "file_name": "sheet_01.pdf",
                        "file_type": "pdf",
                        "total_pages": 2,
                        "processing_time_ms": 1420.5,
                        "pages": [
                            {
                                "page": 1,
                                "text": "Q1. Photosynthesis converts sunlight into glucose ...",
                                "confidence": 97.4,
                                "word_count": 82,
                            },
                            {
                                "page": 2,
                                "text": "Q2. The mitochondria is the powerhouse of the cell ...",
                                "confidence": 94.1,
                                "word_count": 61,
                            },
                        ],
                    }
                }
            },
        },
    },
)
async def extract_text(
    current_user: CurrentUser,
    file: Annotated[
        UploadFile,
        File(description="PDF, PNG, JPG, or JPEG file — maximum 50 MB."),
    ],
    _rate: None = Depends(ocr_limiter),
) -> OcrResponse:
    """
    OCR endpoint — extracts page-level text from an uploaded answer sheet.

    Returns one `OcrPage` per page with `text`, `confidence` (%), and `word_count`.
    """
    timer_start = time.perf_counter()

    logger.info(
        "extract_text: user=%s file=%r content_type=%r",
        current_user.id,
        file.filename,
        file.content_type,
    )

    service = OcrService()

    try:
        result = await service.process(file, timer_start=timer_start)
    except HTTPException:
        raise  # Already formatted by OcrService custom exceptions
    except Exception as exc:
        logger.exception(
            "extract_text: unexpected error user=%s file=%r",
            current_user.id, file.filename,
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An unexpected server error occurred during OCR processing.",
        ) from exc

    logger.info(
        "extract_text: SUCCESS user=%s file=%r pages=%d time=%.0fms",
        current_user.id,
        file.filename,
        result.total_pages,
        result.processing_time_ms,
    )

    return result


# ═══════════════════════════════════════════════════════════════════════════════
# GET /health
# ═══════════════════════════════════════════════════════════════════════════════

@router.get(
    "/health",
    status_code=status.HTTP_200_OK,
    summary="OCR engine readiness probe",
    include_in_schema=True,
    tags=["OCR"],
)
async def ocr_health() -> dict:
    """
    Checks which OCR engines are importable and ready to serve requests.

    Does NOT run inference — simply verifies library availability.
    Returns 200 regardless of engine availability so the load-balancer
    health check always passes; the `engines` field reports actual status.
    """
    engines: dict[str, str] = {}

    try:
        import paddleocr  # type: ignore[import-untyped]  # noqa: F401
        engines["paddleocr"] = "available"
    except ImportError:
        engines["paddleocr"] = "not installed"

    try:
        import pytesseract  # noqa: F401
        pytesseract.get_tesseract_version()
        engines["tesseract"] = "available"
    except Exception:
        engines["tesseract"] = "not available"

    try:
        import pdf2image  # noqa: F401
        engines["pdf2image"] = "available"
    except ImportError:
        engines["pdf2image"] = "not installed"

    return {
        "status": "ready",
        "engines": engines,
    }
